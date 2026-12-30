"""Fixed-origin transactional email submission. No redirects, proxies or SDK."""

import asyncio
import hashlib
import json
import ssl
from datetime import datetime, timedelta
from http.client import HTTPSConnection
from threading import Event
from time import monotonic
from uuid import UUID

from pydantic import SecretStr

from app.core.config import RESEND_ADDRESS
from app.db.base import utc_now
from app.db.fields import validate_email_syntax
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome

_MAX_RESPONSE = 8192
IDEMPOTENCY_SAFETY_WINDOW = timedelta(hours=23)


def _response(status: int, raw: bytes) -> UUID:
    if 300 <= status < 400 or status in (401, 403, 404, 405):
        raise DeliveryFailure(DeliveryOutcome.CONFIGURATION)
    if status == 408:
        raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)
    if 500 <= status <= 599:
        raise DeliveryFailure(DeliveryOutcome.RETRYABLE)
    try:
        data = json.loads(raw.decode("utf-8")) if len(raw) <= _MAX_RESPONSE else None
    except (ValueError, RecursionError):
        data = None
    if status == 429:
        if isinstance(data, dict) and data.get("name") in (
            "daily_quota_exceeded",
            "monthly_quota_exceeded",
        ):
            raise DeliveryFailure(DeliveryOutcome.CONFIGURATION)
        raise DeliveryFailure(DeliveryOutcome.RETRYABLE)
    if (
        status == 409
        and isinstance(data, dict)
        and data.get("name") == "concurrent_idempotent_requests"
    ):
        raise DeliveryFailure(DeliveryOutcome.RETRYABLE)
    if 400 <= status <= 499:
        raise DeliveryFailure(DeliveryOutcome.PERMANENT)
    if status == 200 and isinstance(data, dict) and set(data) == {"id"}:
        value = data["id"]
        if isinstance(value, str):
            try:
                reference = UUID(value)
            except ValueError:
                pass
            else:
                if reference.int and str(reference) == value.lower():
                    return reference
    raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)


class ResendTransport:
    """Return the provider acceptance reference only. Never log the response."""

    def __init__(
        self,
        key: SecretStr,
        *,
        timeout: float,
        allowed_recipients: tuple[str, ...] | None = None,
    ) -> None:
        if not 1 <= timeout <= 15:
            raise DeliveryFailure(DeliveryOutcome.CONFIGURATION)
        self._allowed_recipients = (
            frozenset(allowed_recipients) if allowed_recipients is not None else None
        )
        self._key = key
        self._timeout = timeout

    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        text: str,
        html: str,
        logical_id: str,
        expires_at: datetime,
        logical_created_at: datetime | None = None,
        reply_to: str | None = None,
    ) -> UUID:
        try:
            valid = validate_email_syntax(recipient) == recipient
        except ValueError:
            valid = False
        try:
            valid_reply_to = (
                reply_to is None or validate_email_syntax(reply_to) == reply_to
            )
        except ValueError:
            valid_reply_to = False
        if (
            (
                self._allowed_recipients is not None
                and recipient not in self._allowed_recipients
            )
            or not valid
            or not logical_id
            or not subject
            or not subject.isprintable()
            or not valid_reply_to
            or (
                logical_created_at is not None
                and utc_now() >= logical_created_at + IDEMPOTENCY_SAFETY_WINDOW
            )
            or utc_now() >= expires_at
        ):
            raise DeliveryFailure(DeliveryOutcome.PERMANENT)
        payload: dict[str, object] = {
            "from": f"OPV AI Connect <{RESEND_ADDRESS}>",
            "to": [recipient],
            "subject": subject,
            "text": text,
            "html": html,
        }
        if reply_to is not None:
            payload["reply_to"] = reply_to
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        opaque = hashlib.sha256(logical_id.encode()).hexdigest()
        cancelled = Event()
        deadline = monotonic() + self._timeout
        try:
            async with asyncio.timeout(self._timeout):
                return await asyncio.to_thread(
                    self._post,
                    body,
                    opaque,
                    expires_at,
                    logical_created_at,
                    deadline,
                    cancelled,
                )
        except DeliveryFailure:
            raise
        except ssl.SSLCertVerificationError:
            outcome = DeliveryOutcome.CONFIGURATION
        except Exception:
            outcome = DeliveryOutcome.AMBIGUOUS
        finally:
            cancelled.set()
        raise DeliveryFailure(outcome)

    def _post(
        self,
        body: bytes,
        opaque: str,
        expires_at: datetime,
        logical_created_at: datetime | None,
        deadline: float,
        cancelled: Event,
    ) -> UUID:
        connection = HTTPSConnection(
            "api.resend.com",
            timeout=self._timeout,
            context=ssl.create_default_context(),
        )
        try:
            connection.set_debuglevel(0)
            if cancelled.is_set() or monotonic() >= deadline:
                raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)
            if utc_now() >= expires_at:
                raise DeliveryFailure(DeliveryOutcome.PERMANENT)
            if (
                logical_created_at is not None
                and utc_now() >= logical_created_at + IDEMPOTENCY_SAFETY_WINDOW
            ):
                raise DeliveryFailure(DeliveryOutcome.PERMANENT)
            connection.connect()
            if cancelled.is_set() or monotonic() >= deadline:
                raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)
            if utc_now() >= expires_at:
                raise DeliveryFailure(DeliveryOutcome.PERMANENT)
            if (
                logical_created_at is not None
                and utc_now() >= logical_created_at + IDEMPOTENCY_SAFETY_WINDOW
            ):
                raise DeliveryFailure(DeliveryOutcome.PERMANENT)
            connection.request(
                "POST",
                "/emails",
                body=body,
                headers={
                    "Authorization": "Bearer " + self._key.get_secret_value(),
                    "Content-Type": "application/json",
                    "User-Agent": "OPV-AI-Connect/1.0",
                    "Idempotency-Key": opaque,
                },
            )
            with connection.getresponse() as response:
                return _response(response.status, response.read(_MAX_RESPONSE + 1))
        finally:
            connection.close()
