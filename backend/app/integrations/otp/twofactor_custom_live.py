"""Worker-only transport for 2Factor's path-credential Custom OTP API."""

import asyncio
import json
import re
import ssl
from http.client import HTTPSConnection
from threading import Event
from time import monotonic
from urllib.parse import quote

from app.core.config import AuthWorkerSettings
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome

_HOST = "2factor.in"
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


def _accepted(status: int, raw: bytes) -> None:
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
        and set(data) == {"Status", "Details"}
        and data.get("Status") == "Success"
        and isinstance(data.get("Details"), str)
        and _SESSION_ID.fullmatch(data["Details"]) is not None
    ):
        return
    raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)


class TwoFactorCustomLiveSmsOtpProvider:
    """Submit one backend-generated OTP using the account's Custom OTP route."""

    def __init__(self, settings: AuthWorkerSettings) -> None:
        if (
            settings.auth_sms_provider != "2factor_custom_live"
            or settings.twofactor_api_key is None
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
        request_target = "/API/V1/{}/SMS/{}/{}/{}".format(
            quote(self._api_key.get_secret_value(), safe=""),
            quote(destination, safe=""),
            quote(code, safe=""),
            quote(self._template_name, safe=""),
        )
        cancelled = Event()
        deadline = monotonic() + self._timeout
        try:
            async with asyncio.timeout(self._timeout):
                await asyncio.to_thread(self._get, request_target, deadline, cancelled)
        except DeliveryFailure:
            raise
        except ssl.SSLCertVerificationError:
            raise DeliveryFailure(DeliveryOutcome.CONFIGURATION) from None
        except Exception:
            # The request target contains the credential, destination and OTP.
            raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS) from None
        finally:
            cancelled.set()

    def _get(self, request_target: str, deadline: float, cancelled: Event) -> None:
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
                "GET",
                request_target,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "OPV-AI-Connect/1.0",
                },
            )
            with connection.getresponse() as response:
                raw = response.read(_MAX_RESPONSE + 1)
                _accepted(response.status, raw)
        finally:
            connection.close()
