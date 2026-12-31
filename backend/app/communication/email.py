"""Email delivery providers: Resend HTTPS transport and in-memory Mock."""

from __future__ import annotations

import asyncio
import hashlib
import json
import ssl
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPSConnection
from threading import Event
from time import monotonic
from typing import Protocol
from uuid import UUID

from app.config import RESEND_FROM_ADDRESS
from app.database import utc_now


class DeliveryError(Exception):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class EmailSender(Protocol):
    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        text: str,
        html: str,
        idempotency_key: str,
        expires_at: datetime,
    ) -> str: ...


@dataclass(slots=True)
class MockEmailRecord:
    recipient: str
    subject: str
    text: str
    html: str
    idempotency_key: str
    reference: str


class MockEmailSender:
    """In-memory email sender for automated tests and offline development."""

    def __init__(self) -> None:
        self.sent: list[MockEmailRecord] = []
        self._by_key: dict[str, str] = {}

    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        text: str,
        html: str,
        idempotency_key: str,
        expires_at: datetime,
    ) -> str:
        if utc_now() >= expires_at:
            raise DeliveryError("Message expired before delivery", retryable=False)
        if idempotency_key in self._by_key:
            return self._by_key[idempotency_key]
        reference = f"mock-email-{len(self.sent) + 1}"
        self._by_key[idempotency_key] = reference
        self.sent.append(
            MockEmailRecord(
                recipient=recipient,
                subject=subject,
                text=text,
                html=html,
                idempotency_key=idempotency_key,
                reference=reference,
            )
        )
        return reference


class ResendEmailSender:
    """Direct HTTPS Resend API transport with Idempotency-Key and no redirects."""

    _HOST = "api.resend.com"
    _PATH = "/emails"
    _MAX_RESPONSE = 8192

    def __init__(
        self,
        *,
        api_key: str,
        from_address: str = RESEND_FROM_ADDRESS,
        timeout: float = 10.0,
        allowed_recipients: tuple[str, ...] = (),
    ) -> None:
        self._api_key = api_key
        self._from_address = from_address
        self._timeout = timeout
        self._allowed = (
            frozenset(r.strip().lower() for r in allowed_recipients if r.strip())
            if allowed_recipients
            else None
        )

    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        text: str,
        html: str,
        idempotency_key: str,
        expires_at: datetime,
    ) -> str:
        normalized = recipient.strip().lower()
        if self._allowed is not None and normalized not in self._allowed:
            raise DeliveryError(
                "Recipient is not in RESEND_ALLOWED_RECIPIENTS", retryable=False
            )
        if utc_now() >= expires_at:
            raise DeliveryError("Message expired before delivery", retryable=False)

        payload = {
            "from": f"OPV AI Connect <{self._from_address}>",
            "to": [normalized],
            "subject": subject,
            "text": text,
            "html": html,
        }
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        opaque_idem = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        cancelled = Event()
        deadline = monotonic() + self._timeout
        try:
            async with asyncio.timeout(self._timeout):
                return await asyncio.to_thread(
                    self._post, body, opaque_idem, deadline, cancelled
                )
        except DeliveryError:
            raise
        except ssl.SSLCertVerificationError as exc:
            raise DeliveryError(
                "TLS verification failed for Resend", retryable=False
            ) from exc
        except Exception as exc:
            raise DeliveryError(
                "Transient Resend transport error", retryable=True
            ) from exc
        finally:
            cancelled.set()

    def _post(
        self,
        body: bytes,
        opaque_idem: str,
        deadline: float,
        cancelled: Event,
    ) -> str:
        conn = HTTPSConnection(
            self._HOST,
            timeout=self._timeout,
            context=ssl.create_default_context(),
        )
        try:
            if cancelled.is_set() or monotonic() >= deadline:
                raise DeliveryError("Resend request timed out", retryable=True)
            conn.request(
                "POST",
                self._PATH,
                body=body,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Idempotency-Key": opaque_idem,
                    "User-Agent": "OPV-AI-Connect/2.0",
                },
            )
            with conn.getresponse() as resp:
                raw = resp.read(self._MAX_RESPONSE + 1)
                return self._parse_response(resp.status, raw)
        finally:
            conn.close()

    def _parse_response(self, status: int, raw: bytes) -> str:
        if 300 <= status < 400 or status in (401, 403, 404, 405):
            raise DeliveryError(
                f"Resend configuration error ({status})", retryable=False
            )
        if status == 408 or status == 429 or status >= 500:
            raise DeliveryError(f"Resend temporary error ({status})", retryable=True)
        if 400 <= status < 500:
            raise DeliveryError(f"Resend rejected message ({status})", retryable=False)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise DeliveryError("Invalid Resend JSON response", retryable=True) from exc
        ref = data.get("id") if isinstance(data, dict) else None
        if isinstance(ref, str):
            try:
                UUID(ref)
                return ref
            except ValueError:
                pass
        raise DeliveryError("Unexpected Resend response payload", retryable=True)
