"""Communication outbox enqueueing and provider construction."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.auth.models import OtpChannel, OtpPurpose
from app.auth.security import CryptoBox
from app.communication.email import EmailSender, MockEmailSender, ResendEmailSender
from app.communication.sms import MockSmsSender, SmsSender, TwoFactorSmsSender
from app.config import Settings
from app.database import utc_now


def build_email_sender(settings: Settings) -> EmailSender | None:
    if settings.auth_email_provider == "mock":
        return MockEmailSender()
    if settings.auth_email_provider == "resend":
        if settings.resend_api_key is None:
            raise RuntimeError("RESEND_API_KEY is required")
        return ResendEmailSender(
            api_key=settings.resend_api_key.get_secret_value(),
            from_address=settings.auth_email_from,
            timeout=settings.resend_timeout_seconds,
            allowed_recipients=settings.resend_allowed_recipients,
        )
    return None


def build_sms_sender(settings: Settings) -> SmsSender | None:
    if settings.auth_sms_provider == "mock":
        return MockSmsSender()
    if settings.auth_sms_provider == "2factor":
        if settings.twofactor_api_key is None or not settings.twofactor_template_name:
            raise RuntimeError(
                "TWOFACTOR_API_KEY and TWOFACTOR_TEMPLATE_NAME are required"
            )
        return TwoFactorSmsSender(
            api_key=settings.twofactor_api_key.get_secret_value(),
            template_name=settings.twofactor_template_name,
            timeout=settings.twofactor_timeout_seconds,
            allowed_numbers=settings.twofactor_allowed_numbers,
        )
    return None


class CommunicationService:
    """Enqueues encrypted OTP and security notice jobs into communication_outbox."""

    def __init__(
        self,
        db: AsyncDatabase[dict[str, Any]],
        crypto: CryptoBox,
        *,
        max_attempts: int = 5,
    ) -> None:
        self._outbox = db["communication_outbox"]
        self._crypto = crypto
        self._max_attempts = max_attempts

    async def enqueue_otp(
        self,
        *,
        channel: OtpChannel,
        purpose: OtpPurpose,
        recipient: str,
        code: str,
        challenge_id: str,
        resend_count: int,
        expires_at: datetime,
        session: AsyncClientSession | None = None,
    ) -> str:
        now = utc_now()
        job_id = str(uuid4())
        idempotency_key = f"otp:{challenge_id}:{resend_count}"
        doc = {
            "_id": job_id,
            "job_type": "otp",
            "channel": channel.value,
            "recipient_encrypted": self._crypto.encrypt_json({"recipient": recipient}),
            "payload_encrypted": self._crypto.encrypt_json(
                {
                    "purpose": purpose.value,
                    "code": code,
                    "challenge_id": challenge_id,
                    "otp_expires_at": expires_at.isoformat(),
                }
            ),
            "status": "queued",
            "attempts": 0,
            "max_attempts": self._max_attempts,
            "next_attempt_at": now,
            "lease_expires_at": None,
            "worker_id": None,
            "idempotency_key": idempotency_key,
            "provider": None,
            "provider_reference": None,
            "last_error": None,
            "sent_at": None,
            "created_at": now,
            "updated_at": now,
            "expires_at": expires_at,
        }
        try:
            await self._outbox.insert_one(doc, session=session)
        except DuplicateKeyError:
            pass
        return job_id

    async def enqueue_security_notice(
        self,
        *,
        recipient: str,
        event: str,
        idempotency_key: str,
        session: AsyncClientSession | None = None,
    ) -> str:
        now = utc_now()
        job_id = str(uuid4())
        expires_at = utc_now().replace(microsecond=0)
        from datetime import timedelta

        expires_at = expires_at + timedelta(days=7)
        doc = {
            "_id": job_id,
            "job_type": "security_notice",
            "channel": OtpChannel.EMAIL.value,
            "recipient_encrypted": self._crypto.encrypt_json({"recipient": recipient}),
            "payload_encrypted": self._crypto.encrypt_json({"event": event}),
            "status": "queued",
            "attempts": 0,
            "max_attempts": self._max_attempts,
            "next_attempt_at": now,
            "lease_expires_at": None,
            "worker_id": None,
            "idempotency_key": f"notice:{idempotency_key}",
            "provider": None,
            "provider_reference": None,
            "last_error": None,
            "sent_at": None,
            "created_at": now,
            "updated_at": now,
            "expires_at": expires_at,
        }
        try:
            await self._outbox.insert_one(doc, session=session)
        except DuplicateKeyError:
            pass
        return job_id
