"""Resend/Svix webhook verification and sanitized event parsing."""

import base64
import binascii
import hashlib
import hmac
import json
import time
from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum


class ProviderEventOutcome(StrEnum):
    APPLIED = "applied"
    ALREADY_PROCESSED = "already_processed"
    STALE = "stale"
    UNKNOWN_REFERENCE = "unknown_reference"
    AMBIGUOUS_REFERENCE = "ambiguous_reference"


SUPPORTED_EMAIL_EVENTS = frozenset(
    {
        "email.sent",
        "email.delivered",
        "email.delivery_delayed",
        "email.bounced",
        "email.complained",
        "email.failed",
    }
)

EVENT_RANK = {
    "email.sent": 10,
    "email.delivery_delayed": 20,
    "email.delivered": 30,
    "email.bounced": 40,
    "email.complained": 40,
    "email.failed": 40,
}

EVENT_STATUS = {
    "email.sent": "accepted",
    "email.delivery_delayed": "delayed",
    "email.delivered": "delivered",
    "email.bounced": "bounced",
    "email.complained": "complained",
    "email.failed": "failed",
}


class InvalidWebhook(Exception):
    pass


def _secret_bytes(secret: str) -> bytes:
    value = secret.strip()
    if value.startswith("whsec_"):
        value = value[6:]
        try:
            return base64.b64decode(value + "=" * (-len(value) % 4), validate=True)
        except (ValueError, binascii.Error):
            raise InvalidWebhook("Invalid signing secret") from None
    return value.encode("utf-8")


def verify_resend_signature(
    *,
    raw_body: bytes,
    secret: str,
    svix_id: str,
    svix_timestamp: str,
    svix_signature: str,
    tolerance_seconds: int = 300,
    now: float | None = None,
) -> None:
    if not svix_id or not re_fullmatch_safe(svix_id):
        raise InvalidWebhook("Invalid Svix id")
    try:
        timestamp = int(svix_timestamp)
    except (TypeError, ValueError):
        raise InvalidWebhook("Invalid Svix timestamp") from None
    current = time.time() if now is None else now
    if abs(current - timestamp) > tolerance_seconds:
        raise InvalidWebhook("Stale Svix timestamp")

    signed = f"{svix_id}.{svix_timestamp}".encode("ascii") + b"." + raw_body
    digest = hmac.new(_secret_bytes(secret), signed, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("ascii")
    supplied: list[str] = []
    for item in svix_signature.split():
        if item.startswith("v1,"):
            supplied.append(item[3:])
        elif "," in item:
            for candidate in item.split(","):
                if candidate.startswith("v1="):
                    supplied.append(candidate[3:])
    if not supplied or not any(
        hmac.compare_digest(expected, candidate) for candidate in supplied
    ):
        raise InvalidWebhook("Invalid signature")


def re_fullmatch_safe(value: str) -> bool:
    return (
        bool(value)
        and len(value) <= 128
        and all(
            char in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._:-"
            for char in value
        )
    )


def parse_resend_event(raw_body: bytes) -> tuple[str, str, str, datetime]:
    try:
        payload = json.loads(raw_body.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise InvalidWebhook("Malformed JSON") from None
    if not isinstance(payload, dict):
        raise InvalidWebhook("Malformed event")
    event_type = payload.get("type")
    data = payload.get("data")
    created_at = payload.get("created_at")
    if (
        event_type not in SUPPORTED_EMAIL_EVENTS
        or not isinstance(data, dict)
        or not isinstance(created_at, str)
    ):
        raise InvalidWebhook("Unsupported or malformed event")
    email_id = data.get("email_id")
    if not isinstance(email_id, str) or not re_fullmatch_safe(email_id):
        raise InvalidWebhook("Malformed provider reference")
    try:
        event_time = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        raise InvalidWebhook("Malformed event timestamp") from None
    if event_time.tzinfo is None:
        raise InvalidWebhook("Event timestamp requires timezone") from None
    return event_type, email_id, hashlib.sha256(raw_body).hexdigest(), event_time


def _unique_object(pairs: Iterable[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result
