from datetime import datetime
from typing import Protocol
from uuid import UUID

from pydantic import SecretStr

from app.db.fields import EmailAddress
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome
from app.integrations.resend import ResendTransport
from app.modules.notifications.email_templates import TransactionalEmail


class NotificationProvider(Protocol):
    async def send(
        self,
        channel: str,
        recipient: str,
        message: str,
        *,
        idempotency_key: str,
        email: TransactionalEmail | None = None,
        logical_created_at: datetime | None = None,
        expires_at: datetime | None = None,
    ) -> UUID | None: ...


class MockNotificationProvider:
    def __init__(self) -> None:
        self.deliveries: list[tuple[str, str, str]] = []
        self.email_payloads: list[TransactionalEmail] = []
        self.failure = False
        self._keys: set[str] = set()

    async def send(
        self,
        channel: str,
        recipient: str,
        message: str,
        *,
        idempotency_key: str,
        email: TransactionalEmail | None = None,
        logical_created_at: datetime | None = None,
        expires_at: datetime | None = None,
    ) -> UUID | None:
        del logical_created_at, expires_at
        if self.failure:
            raise DeliveryFailure(DeliveryOutcome.RETRYABLE)
        if idempotency_key in self._keys:
            return None
        self._keys.add(idempotency_key)
        self.deliveries.append((channel, recipient, message))
        if email is not None:
            self.email_payloads.append(email)
        return None


class ResendNotificationProvider:
    email_only = True

    def __init__(self, transport: ResendTransport, *, expected_reply_to: str) -> None:
        self._transport = transport
        self._expected_reply_to = expected_reply_to

    async def send(
        self,
        channel: str,
        recipient: str,
        message: str,
        *,
        idempotency_key: str,
        email: TransactionalEmail | None = None,
        logical_created_at: datetime | None = None,
        expires_at: datetime | None = None,
    ) -> UUID:
        del message
        if (
            channel != "email"
            or email is None
            or not isinstance(logical_created_at, datetime)
            or not isinstance(expires_at, datetime)
            or email.reply_to != self._expected_reply_to
        ):
            raise DeliveryFailure(DeliveryOutcome.CONFIGURATION)
        return await self._transport.send(
            recipient=recipient,
            subject=email.subject,
            text=email.text,
            html=email.html,
            logical_id=idempotency_key,
            logical_created_at=logical_created_at,
            expires_at=expires_at,
            reply_to=email.reply_to,
        )


def build_transactional_email_provider(
    *,
    provider: str,
    api_key: SecretStr | None,
    timeout: float,
    allowed_recipients: tuple[EmailAddress, ...],
    support_email: str | None,
) -> NotificationProvider:
    if provider == "mock":
        return MockNotificationProvider()
    if provider != "resend" or api_key is None or support_email is None:
        raise ValueError("Transactional email provider configuration is invalid")
    return ResendNotificationProvider(
        ResendTransport(
            api_key,
            timeout=timeout,
            allowed_recipients=allowed_recipients or None,
        ),
        expected_reply_to=support_email,
    )
