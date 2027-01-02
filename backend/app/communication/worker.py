"""Unified background communication worker for email, SMS, and security notices."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.auth.models import OtpPurpose
from app.auth.security import CryptoBox
from app.communication.email import DeliveryError, EmailSender
from app.communication.sms import SmsSender
from app.communication.templates.email import (
    render_otp_email,
    render_security_notice_email,
)
from app.database import ensure_utc, utc_now

logger = logging.getLogger(__name__)


class CommunicationWorker:
    """Claims queued outbox jobs atomically and dispatches via configured providers."""

    def __init__(
        self,
        db: AsyncDatabase[dict[str, Any]],
        crypto: CryptoBox,
        *,
        email_sender: EmailSender | None,
        sms_sender: SmsSender | None,
        support_email: str | None = None,
        email_provider_name: str = "disabled",
        sms_provider_name: str = "disabled",
        poll_interval_seconds: float = 1.0,
        lease_seconds: int = 30,
    ) -> None:
        self._outbox = db["communication_outbox"]
        self._crypto = crypto
        self._email_sender = email_sender
        self._sms_sender = sms_sender
        self._support_email = support_email
        self._email_provider_name = email_provider_name
        self._sms_provider_name = sms_provider_name
        self._poll_interval = poll_interval_seconds
        self._lease_seconds = lease_seconds
        self._worker_id = f"worker-{uuid4().hex[:8]}"

    async def _claim_next(self) -> dict[str, Any] | None:
        now = utc_now()
        lease_until = now + timedelta(seconds=self._lease_seconds)
        return await self._outbox.find_one_and_update(
            {
                "$or": [
                    {"status": "queued", "next_attempt_at": {"$lte": now}},
                    {"status": "processing", "lease_expires_at": {"$lte": now}},
                ]
            },
            {
                "$set": {
                    "status": "processing",
                    "worker_id": self._worker_id,
                    "lease_expires_at": lease_until,
                    "updated_at": now,
                },
                "$inc": {"attempts": 1},
            },
            sort=[("next_attempt_at", 1)],
            return_document=ReturnDocument.AFTER,
        )

    async def _mark_sent(
        self,
        job_id: str,
        *,
        provider: str,
        reference: str,
    ) -> None:
        now = utc_now()
        await self._outbox.update_one(
            {"_id": job_id, "worker_id": self._worker_id},
            {
                "$set": {
                    "status": "sent",
                    "provider": provider,
                    "provider_reference": reference,
                    "sent_at": now,
                    "lease_expires_at": None,
                    "last_error": None,
                    "updated_at": now,
                    "expires_at": now + timedelta(days=7),
                }
            },
        )

    async def _mark_failure(
        self,
        job: dict[str, Any],
        *,
        error: str,
        retryable: bool,
    ) -> None:
        now = utc_now()
        attempts = int(job.get("attempts", 1))
        max_attempts = int(job.get("max_attempts", 5))
        if retryable and attempts < max_attempts:
            backoff = min(60, 2**attempts)
            await self._outbox.update_one(
                {"_id": job["_id"], "worker_id": self._worker_id},
                {
                    "$set": {
                        "status": "queued",
                        "next_attempt_at": now + timedelta(seconds=backoff),
                        "lease_expires_at": None,
                        "last_error": error[:200],
                        "updated_at": now,
                    }
                },
            )
            return

        await self._outbox.update_one(
            {"_id": job["_id"], "worker_id": self._worker_id},
            {
                "$set": {
                    "status": "failed",
                    "lease_expires_at": None,
                    "last_error": error[:200],
                    "updated_at": now,
                    "expires_at": now + timedelta(days=7),
                }
            },
        )

    async def _process_job(self, job: dict[str, Any]) -> None:
        job_id = str(job["_id"])
        channel = str(job["channel"])
        job_type = str(job["job_type"])
        idempotency_key = str(job["idempotency_key"])
        expires_at = ensure_utc(job["expires_at"])

        try:
            recipient = str(
                self._crypto.decrypt_json(job["recipient_encrypted"])["recipient"]
            )
            payload = self._crypto.decrypt_json(job["payload_encrypted"])

            if channel == "email":
                if self._email_sender is None:
                    raise DeliveryError("Email provider is disabled", retryable=False)
                if job_type == "otp":
                    purpose = OtpPurpose(str(payload["purpose"]))
                    code = str(payload["code"])
                    otp_exp = datetime.fromisoformat(str(payload["otp_expires_at"]))
                    rendered = render_otp_email(
                        purpose=purpose,
                        code=code,
                        expires_at=otp_exp,
                        support_email=self._support_email,
                    )
                else:
                    rendered = render_security_notice_email(
                        event=str(payload["event"]),
                        support_email=self._support_email,
                    )
                ref = await self._email_sender.send(
                    recipient=recipient,
                    subject=rendered.subject,
                    text=rendered.text,
                    html=rendered.html,
                    idempotency_key=idempotency_key,
                    expires_at=expires_at,
                )
                await self._mark_sent(
                    job_id,
                    provider=self._email_provider_name,
                    reference=ref,
                )
            elif channel == "phone":
                if self._sms_sender is None:
                    raise DeliveryError("SMS provider is disabled", retryable=False)
                code = str(payload["code"])
                ref = await self._sms_sender.send(
                    destination=recipient,
                    code=code,
                    idempotency_key=idempotency_key,
                )
                await self._mark_sent(
                    job_id,
                    provider=self._sms_provider_name,
                    reference=ref,
                )
            else:
                raise DeliveryError(f"Unsupported channel {channel}", retryable=False)
        except DeliveryError as exc:
            logger.warning("Delivery failed for job %s (%s): %s", job_id, channel, exc)
            await self._mark_failure(job, error=str(exc), retryable=exc.retryable)
        except Exception as exc:
            logger.exception("Unexpected worker error for job %s", job_id)
            await self._mark_failure(job, error=type(exc).__name__, retryable=False)

    async def run_once(self, *, max_jobs: int = 25) -> int:
        processed = 0
        while processed < max_jobs:
            job = await self._claim_next()
            if job is None:
                break
            await self._process_job(job)
            processed += 1
        return processed

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        logger.info("CommunicationWorker %s started", self._worker_id)
        while not stop_event.is_set():
            try:
                processed = await self.run_once()
                if processed == 0:
                    try:
                        await asyncio.wait_for(
                            stop_event.wait(), timeout=self._poll_interval
                        )
                    except TimeoutError:
                        pass
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("CommunicationWorker poll error")
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=self._poll_interval
                    )
                except TimeoutError:
                    pass
        logger.info("CommunicationWorker %s stopped", self._worker_id)
