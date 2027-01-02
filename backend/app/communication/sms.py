"""SMS OTP delivery providers: 2Factor Custom OTP transport and in-memory Mock."""

from __future__ import annotations

import asyncio
import json
import re
import ssl
from dataclasses import dataclass
from http.client import HTTPSConnection
from threading import Event
from time import monotonic
from typing import Protocol
from urllib.parse import quote

from app.communication.email import DeliveryError

_INDIAN_MOBILE = re.compile(r"^\+91[6-9][0-9]{9}$")
_OTP_RE = re.compile(r"^[0-9]{6}$")
_SESSION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class SmsSender(Protocol):
    async def send(
        self,
        *,
        destination: str,
        code: str,
        idempotency_key: str,
    ) -> str: ...


@dataclass(slots=True)
class MockSmsRecord:
    destination: str
    code: str
    idempotency_key: str
    reference: str


class MockSmsSender:
    """In-memory SMS sender for automated tests and offline development."""

    def __init__(self) -> None:
        self.sent: list[MockSmsRecord] = []
        self._by_key: dict[str, str] = {}

    async def send(
        self,
        *,
        destination: str,
        code: str,
        idempotency_key: str,
    ) -> str:
        if idempotency_key in self._by_key:
            return self._by_key[idempotency_key]
        reference = f"mock-sms-{len(self.sent) + 1}"
        self._by_key[idempotency_key] = reference
        self.sent.append(
            MockSmsRecord(
                destination=destination,
                code=code,
                idempotency_key=idempotency_key,
                reference=reference,
            )
        )
        return reference


class TwoFactorSmsSender:
    """2Factor path-credential Custom OTP route for approved Indian numbers."""

    _HOST = "2factor.in"
    _MAX_RESPONSE = 4096

    def __init__(
        self,
        *,
        api_key: str,
        template_name: str,
        timeout: float = 10.0,
        allowed_numbers: tuple[str, ...] = (),
    ) -> None:
        self._api_key = api_key
        self._template_name = template_name
        self._timeout = timeout
        self._allowed = (
            frozenset(n.strip() for n in allowed_numbers if n.strip())
            if allowed_numbers
            else None
        )

    async def send(
        self,
        *,
        destination: str,
        code: str,
        idempotency_key: str,
    ) -> str:
        if self._allowed is not None and destination not in self._allowed:
            raise DeliveryError(
                "Destination is not in TWOFACTOR_ALLOWED_NUMBERS", retryable=False
            )
        if _INDIAN_MOBILE.fullmatch(destination) is None:
            raise DeliveryError(
                "2Factor supports valid Indian +91 mobile numbers only", retryable=False
            )
        if _OTP_RE.fullmatch(code) is None or not idempotency_key:
            raise DeliveryError("Invalid OTP payload for SMS", retryable=False)

        request_target = "/API/V1/{}/SMS/{}/{}/{}".format(
            quote(self._api_key, safe=""),
            quote(destination, safe=""),
            quote(code, safe=""),
            quote(self._template_name, safe=""),
        )
        cancelled = Event()
        deadline = monotonic() + self._timeout
        try:
            async with asyncio.timeout(self._timeout):
                return await asyncio.to_thread(
                    self._get, request_target, deadline, cancelled
                )
        except DeliveryError:
            raise
        except ssl.SSLCertVerificationError as exc:
            raise DeliveryError(
                "TLS verification failed for 2Factor", retryable=False
            ) from exc
        except Exception as exc:
            # Never leak request_target (contains API key, phone, and OTP).
            raise DeliveryError(
                "Transient 2Factor transport error", retryable=True
            ) from exc
        finally:
            cancelled.set()

    def _get(self, request_target: str, deadline: float, cancelled: Event) -> str:
        conn = HTTPSConnection(
            self._HOST,
            timeout=self._timeout,
            context=ssl.create_default_context(),
        )
        try:
            conn.set_debuglevel(0)
            if cancelled.is_set() or monotonic() >= deadline:
                raise DeliveryError("2Factor request timed out", retryable=True)
            conn.request(
                "GET",
                request_target,
                headers={
                    "Accept": "application/json",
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
                f"2Factor configuration error ({status})", retryable=False
            )
        if status in (408, 429) or status >= 500:
            raise DeliveryError(f"2Factor temporary error ({status})", retryable=True)
        if 400 <= status < 500:
            raise DeliveryError(f"2Factor rejected SMS ({status})", retryable=False)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise DeliveryError(
                "Invalid 2Factor JSON response", retryable=True
            ) from exc
        if (
            len(raw) <= self._MAX_RESPONSE
            and isinstance(data, dict)
            and data.get("Status") == "Success"
            and isinstance(data.get("Details"), str)
            and _SESSION_ID.fullmatch(data["Details"]) is not None
        ):
            return str(data["Details"])
        raise DeliveryError("Unexpected 2Factor response payload", retryable=True)
