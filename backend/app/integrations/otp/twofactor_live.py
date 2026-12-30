"""Worker-only live transport for 2Factor's header-authenticated OTP API."""

import asyncio
import json
import re
import ssl
from http.client import HTTPSConnection
from threading import Event
from time import monotonic

from app.core.config import AuthWorkerSettings
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome

_HOST = "2factor.in"
_PATH = "/API/V1/OTP/SEND"
_MAX_RESPONSE = 4096
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z")
_INDIAN_MOBILE = re.compile(r"\+91[6-9][0-9]{9}\Z")
_OTP = re.compile(r"[0-9]{6}\Z")


def _object_without_duplicate_keys(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate response key")
        result[key] = value
    return result


def _accepted(status: int, raw: bytes) -> bool:
    if 300 <= status < 400 or status in (401, 403, 404, 405):
        raise DeliveryFailure(DeliveryOutcome.CONFIGURATION)
    if 400 <= status < 500 and status not in (408, 429):
        raise DeliveryFailure(DeliveryOutcome.PERMANENT)
    if status != 200 or status in (408, 429) or status >= 500:
        raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)
    try:
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_object_without_duplicate_keys,
        )
    except (UnicodeDecodeError, ValueError, RecursionError):
        data = None
    if (
        len(raw) <= _MAX_RESPONSE
        and isinstance(data, dict)
        and set(data) == {"status", "session_id"}
        and data.get("status") == "sent"
        and isinstance(data.get("session_id"), str)
        and _SESSION_ID.fullmatch(data["session_id"]) is not None
    ):
        return True
    raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)


class TwoFactorLiveSmsOtpProvider:
    """Submit backend-generated OTPs to one exact allowlisted Indian mobile."""

    def __init__(self, settings: AuthWorkerSettings) -> None:
        if (
            settings.twofactor_api_key is None
            or settings.twofactor_template_name is None
            or len(settings.twofactor_allowed_numbers) != 1
            or not 1 <= settings.twofactor_timeout_seconds <= 15
        ):
            raise DeliveryFailure(DeliveryOutcome.CONFIGURATION)
        self._api_key = settings.twofactor_api_key
        self._template_name = settings.twofactor_template_name
        self._allowed_numbers = frozenset(settings.twofactor_allowed_numbers)
        self._timeout = settings.twofactor_timeout_seconds

    async def send(
        self,
        destination: str,
        code: str,
        *,
        idempotency_key: str,
    ) -> None:
        if (
            destination not in self._allowed_numbers
            or _INDIAN_MOBILE.fullmatch(destination) is None
            or _OTP.fullmatch(code) is None
            or not idempotency_key
        ):
            raise DeliveryFailure(DeliveryOutcome.PERMANENT)
        body = json.dumps(
            {
                "to": destination,
                "template_name": self._template_name,
                "var1": code,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        cancelled = Event()
        deadline = monotonic() + self._timeout
        try:
            async with asyncio.timeout(self._timeout):
                await asyncio.to_thread(self._post, body, deadline, cancelled)
        except DeliveryFailure:
            raise
        except ssl.SSLCertVerificationError:
            raise DeliveryFailure(DeliveryOutcome.CONFIGURATION) from None
        except Exception:
            raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS) from None
        finally:
            cancelled.set()

    def _post(self, body: bytes, deadline: float, cancelled: Event) -> None:
        connection = HTTPSConnection(
            _HOST,
            timeout=self._timeout,
            context=ssl.create_default_context(),
        )
        try:
            connection.set_debuglevel(0)
            if cancelled.is_set() or monotonic() >= deadline:
                raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)
            connection.connect()
            if cancelled.is_set() or monotonic() >= deadline:
                raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)
            connection.request(
                "POST",
                _PATH,
                body=body,
                headers={
                    "X-API-Key": self._api_key.get_secret_value(),
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "OPV-AI-Connect/1.0",
                },
            )
            with connection.getresponse() as response:
                raw = response.read(_MAX_RESPONSE + 1)
                _accepted(response.status, raw)
        finally:
            connection.close()
