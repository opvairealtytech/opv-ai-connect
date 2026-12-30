"""Offline custom OTP contract. No live connections or verification operations."""

import asyncio
import json
import re
import ssl
from http.client import HTTPSConnection
from uuid import UUID

import phonenumbers
from pydantic import SecretStr

from app.core.config import AuthWorkerSettings
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome

_MAX_RESPONSE = 4096


class _OfflineHTTPSConnection(HTTPSConnection):
    """Fail before DNS, TLS or URL construction. Only tests replace this class."""

    def connect(self) -> None:
        raise DeliveryFailure(DeliveryOutcome.CONFIGURATION)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate fields")
    return data


def _classify(status: int, raw: bytes) -> DeliveryOutcome:
    if 300 <= status < 400 or status in (401, 403, 404, 405):
        return DeliveryOutcome.CONFIGURATION
    if status in (400, 413, 415, 422):
        return DeliveryOutcome.PERMANENT
    if status not in (200, 429) or len(raw) > _MAX_RESPONSE:
        return DeliveryOutcome.AMBIGUOUS
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        return DeliveryOutcome.AMBIGUOUS
    if not isinstance(data, dict):
        return DeliveryOutcome.AMBIGUOUS
    if status == 429:
        # A contradictory or missing rejection is unsafe to replay.
        if data.get("Status") == "Error":
            return DeliveryOutcome.RETRYABLE
        return DeliveryOutcome.AMBIGUOUS
    if data.get("Status") == "Error":
        return DeliveryOutcome.PERMANENT
    # Conservative offline fixture. Never accept verification text or an echo.
    details = data.get("Details")
    if (
        set(data) == {"Status", "Details"}
        and data["Status"] == "Success"
        and isinstance(details, str)
    ):
        try:
            reference = UUID(details)
        except ValueError:
            return DeliveryOutcome.AMBIGUOUS
        if reference.int and str(reference) == details.lower():
            return DeliveryOutcome.ACCEPTED
    return DeliveryOutcome.AMBIGUOUS


class TwoFactorSmsOtpProvider:
    def __init__(self, settings: AuthWorkerSettings) -> None:
        if (
            settings.auth_sms_provider != "2factor"
            or settings.environment != "testing"
            or settings.auth_sms_allowed_countries != ("IN",)
            or not settings.auth_sms_circuit_breaker_enabled
            or not settings.twofactor_template_name
            or settings.twofactor_test_key is None
        ):
            raise DeliveryFailure(DeliveryOutcome.CONFIGURATION)
        self._template = settings.twofactor_template_name
        self._key = settings.twofactor_test_key
        self._timeout = settings.twofactor_timeout_seconds

    async def send(self, destination: str, code: str, *, idempotency_key: str) -> None:
        # COM-1 owns the durable attempt fence. No vendor deduplication assumed.
        del idempotency_key
        if not re.fullmatch(r"[+]91[6-9][0-9]{9}", destination) or not re.fullmatch(
            r"[0-9]{6}", code
        ):
            raise DeliveryFailure(DeliveryOutcome.PERMANENT)
        number = phonenumbers.parse(destination, None)
        if not phonenumbers.is_valid_number_for_region(
            number, "IN"
        ) or phonenumbers.number_type(number) not in (
            phonenumbers.PhoneNumberType.MOBILE,
            phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE,
        ):
            raise DeliveryFailure(DeliveryOutcome.PERMANENT)
        phone = SecretStr(destination)
        otp = SecretStr(code)
        del destination, code, number
        try:
            async with asyncio.timeout(self._timeout):
                outcome = await asyncio.to_thread(self._post, phone, otp)
        except Exception:
            outcome = DeliveryOutcome.AMBIGUOUS
        if outcome is not DeliveryOutcome.ACCEPTED:
            raise DeliveryFailure(outcome)

    def _post(self, phone: SecretStr, otp: SecretStr) -> DeliveryOutcome:
        try:
            connection = _OfflineHTTPSConnection(
                "2factor.in",
                timeout=self._timeout,
                context=ssl.create_default_context(),
            )
            try:
                connection.set_debuglevel(0)
                connection.connect()
                # Only an injected test double reaches this path. No redirects.
                connection.request(
                    "POST",
                    "/API/V1/OTP/SEND",
                    body=json.dumps(
                        {
                            "to": phone.get_secret_value(),
                            "template_name": self._template,
                            "var1": otp.get_secret_value(),
                        },
                        separators=(",", ":"),
                    ).encode("utf-8"),
                    headers={
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                        "X-API-Key": self._key.get_secret_value(),
                    },
                )
                with connection.getresponse() as response:
                    return _classify(response.status, response.read(_MAX_RESPONSE + 1))
            finally:
                connection.close()
        except (ssl.SSLCertVerificationError, DeliveryFailure):
            return DeliveryOutcome.CONFIGURATION
        except Exception:
            # Never propagate vendor text, HTTP exceptions or their tracebacks.
            return DeliveryOutcome.AMBIGUOUS
