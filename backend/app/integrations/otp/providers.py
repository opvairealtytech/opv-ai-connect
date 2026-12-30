import asyncio
import hashlib
import json
import smtplib
import ssl
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import SecretStr

from app.integrations.delivery import DeliveryFailure, DeliveryOutcome
from app.modules.auth.models import OtpPurpose
from app.modules.notifications.email_layout import otp_email


class OtpDeliveryError(DeliveryFailure):
    def __init__(
        self, message: str, *, outcome: DeliveryOutcome = DeliveryOutcome.RETRYABLE
    ) -> None:
        super().__init__(outcome)
        self.args = (message,)


@dataclass(frozen=True)
class EmailOtpContext:
    purpose: OtpPurpose
    created_at: datetime
    expires_at: datetime


class EmailOtpProvider(Protocol):
    async def send(
        self,
        destination: str,
        code: str,
        *,
        idempotency_key: str,
        context: EmailOtpContext | None = None,
    ) -> object | None: ...


class SmsOtpProvider(Protocol):
    async def send(
        self, destination: str, code: str, *, idempotency_key: str
    ) -> None: ...


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


class MockOtpProvider:
    def __init__(self) -> None:
        self.deliveries: list[tuple[str, str]] = []
        self.failure: bool = False
        self._idempotency_keys: set[str] = set()

    async def send(
        self,
        destination: str,
        code: str,
        *,
        idempotency_key: str,
        context: EmailOtpContext | None = None,
    ) -> None:
        if self.failure:
            raise OtpDeliveryError("OTP provider unavailable")
        if idempotency_key in self._idempotency_keys:
            return
        self._idempotency_keys.add(idempotency_key)
        self.deliveries.append((destination, code))


class SmtpEmailOtpProvider:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        sender: str,
        username: str | None,
        password: SecretStr | None,
        support_email: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._host = host
        self._port = port
        self._sender = sender
        self._username = username
        self._password = password
        self._support_email = support_email
        self._timeout = timeout

    async def send(
        self,
        destination: str,
        code: str,
        *,
        idempotency_key: str,
        context: EmailOtpContext | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._send_sync,
            destination,
            code,
            idempotency_key,
            context,
        )

    def _send_sync(
        self,
        destination: str,
        code: str,
        idempotency_key: str,
        context: EmailOtpContext | None,
    ) -> None:
        message = EmailMessage()
        message["From"] = self._sender
        message["To"] = destination
        message["Message-ID"] = (
            f"<{hashlib.sha256(idempotency_key.encode()).hexdigest()}@opv-ai-connect>"
        )
        if context is not None:
            email = otp_email(
                purpose=context.purpose,
                code=code,
                expires_at=context.expires_at,
                support_email=self._support_email,
            )
            message["Subject"] = email.subject
            message.set_content(email.text)
            message.add_alternative(email.html, subtype="html")
            message.set_boundary(
                "opv-" + hashlib.sha256(idempotency_key.encode()).hexdigest()
            )
        else:
            # Legacy direct callers do not supply a deadline.
            message["Subject"] = "Your OPV AI Connect verification code"
            message.set_content(
                f"Your OPV AI Connect verification code is {code}. "
                "It expires shortly. If you did not request it, ignore this email."
            )
        try:
            with smtplib.SMTP(
                self._host,
                self._port,
                timeout=self._timeout,
            ) as client:
                client.starttls(context=ssl.create_default_context())
                if self._username is not None and self._password is not None:
                    client.login(
                        self._username,
                        self._password.get_secret_value(),
                    )
                client.send_message(message)
        except (OSError, smtplib.SMTPException):
            raise OtpDeliveryError("OTP provider unavailable") from None


class HttpSmsOtpProvider:
    def __init__(
        self,
        *,
        endpoint: str,
        token: SecretStr,
        sender: str,
        timeout: float = 10.0,
    ) -> None:
        self._endpoint = endpoint
        self._token = token
        self._sender = sender
        self._timeout = timeout

    async def send(
        self,
        destination: str,
        code: str,
        *,
        idempotency_key: str,
    ) -> None:
        await asyncio.to_thread(
            self._send_sync,
            destination,
            code,
            idempotency_key,
        )

    def _send_sync(
        self,
        destination: str,
        code: str,
        idempotency_key: str,
    ) -> None:
        body = json.dumps(
            {
                "sender": self._sender,
                "to": destination,
                "message": (
                    f"Your OPV AI Connect verification code is {code}. "
                    "It expires shortly."
                ),
            }
        ).encode()
        request = Request(
            self._endpoint,
            data=body,
            headers={
                "Authorization": f"Bearer {self._token.get_secret_value()}",
                "Content-Type": "application/json",
                "Idempotency-Key": idempotency_key,
            },
            method="POST",
        )
        try:
            with build_opener(_RejectRedirects()).open(
                request,
                timeout=self._timeout,
            ) as response:
                if response.status < 200 or response.status >= 300:
                    raise DeliveryFailure(DeliveryOutcome.AMBIGUOUS)
        except HTTPError as error:
            error.close()
            if error.code in (401, 403, 404):
                outcome = DeliveryOutcome.CONFIGURATION
            elif error.code == 429:
                outcome = DeliveryOutcome.RETRYABLE
            elif error.code in (400, 405, 413, 415, 422):
                outcome = DeliveryOutcome.PERMANENT
            else:
                outcome = DeliveryOutcome.AMBIGUOUS
            raise OtpDeliveryError("SMS submission failed", outcome=outcome) from None
        except (OSError, URLError, TimeoutError):
            raise OtpDeliveryError(
                "SMS submission unconfirmed", outcome=DeliveryOutcome.AMBIGUOUS
            ) from None
