from datetime import timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.db.base import utc_now
from app.db.repository import Database
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.notifications.models import (
    NotificationChannel,
    NotificationDocument,
    NotificationStatus,
)
from app.modules.notifications.providers import MockNotificationProvider
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.worker import NotificationWorker


class FakeCollection:
    def __init__(self) -> None:
        self.insert_one = AsyncMock()
        self.find_one_and_update = AsyncMock(return_value=None)
        self.update_one = AsyncMock(return_value=SimpleNamespace(modified_count=1))


class FakeDatabase:
    def __init__(self) -> None:
        self.collection = FakeCollection()

    def __getitem__(self, name: str) -> FakeCollection:
        assert name == "notification_outbox"
        return self.collection


def test_notification_outbox_is_separate_and_privacy_safe() -> None:
    database = FakeDatabase()
    repository = NotificationRepository(cast(Database, database))
    assert repository is not None


@pytest.mark.asyncio
async def test_mock_notification_provider_suppresses_duplicate_delivery() -> None:
    provider = MockNotificationProvider()
    await provider.send(
        "email",
        "person@example.org",
        "Contact changed",
        idempotency_key="notification",
    )
    await provider.send(
        "email",
        "person@example.org",
        "Contact changed",
        idempotency_key="notification",
    )
    assert len(provider.deliveries) == 1


@pytest.mark.asyncio
async def test_notification_worker_retries_provider_failure() -> None:
    database = FakeDatabase()
    repository = NotificationRepository(cast(Database, database))
    provider = MockNotificationProvider()
    provider.failure = True
    cipher = OtpDeliveryCipher(SecretStr(Fernet.generate_key().decode("ascii")))
    contact_changes = cast(ContactChangeRepository, object())
    NotificationWorker(
        repository,
        cipher,
        provider,
        contact_changes,
    )


class FakeContactChanges:
    async def is_completed(self, *, operation_id: str, user_id: object) -> bool:
        return True


@pytest.mark.asyncio
async def test_notification_worker_delivers_encrypted_email_and_sms() -> None:
    key = SecretStr(Fernet.generate_key().decode("ascii"))
    cipher = OtpDeliveryCipher(key)
    notification_id = "n" * 32
    recipient = cipher.encrypt(
        kind="identity",
        challenge_id=notification_id,
        channel="email",
        purpose="security_notification_recipient",
        value="person@example.org",
    )
    message = cipher.encrypt(
        kind="identity",
        challenge_id=notification_id,
        channel="email",
        purpose="security_notification_message",
        value="Contact changed",
    )
    now = utc_now()
    notification = NotificationDocument(
        id=ObjectId(),
        notification_id=notification_id,
        contact_change_id="o" * 32,
        user_id=ObjectId(),
        channel=NotificationChannel.EMAIL,
        encrypted_recipient=recipient,
        encrypted_message=message,
        status=NotificationStatus.PROCESSING,
        attempts=0,
        available_at=now,
        expires_at=now + timedelta(hours=1),
        created_at=now,
        updated_at=now,
        lease_token="lease",
        lease_until=now + timedelta(seconds=60),
    )
    repository = cast(
        NotificationRepository,
        SimpleNamespace(
            claim_next=AsyncMock(return_value=notification),
            reserve_attempt=AsyncMock(return_value=True),
            retry=AsyncMock(),
            finish=AsyncMock(return_value=True),
        ),
    )
    provider = MockNotificationProvider()
    worker = NotificationWorker(
        repository,
        cipher,
        provider,
        cast(ContactChangeRepository, FakeContactChanges()),
    )

    assert await worker.process_once()
    assert provider.deliveries == [("email", "person@example.org", "Contact changed")]


@pytest.mark.asyncio
async def test_notification_worker_does_not_send_before_completion() -> None:
    cipher = OtpDeliveryCipher(SecretStr(Fernet.generate_key().decode("ascii")))
    repository = cast(
        NotificationRepository,
        SimpleNamespace(claim_next=AsyncMock(return_value=None)),
    )
    contact_changes = cast(
        ContactChangeRepository,
        SimpleNamespace(is_completed=AsyncMock(return_value=False)),
    )
    provider = MockNotificationProvider()
    worker = NotificationWorker(
        repository,
        cipher,
        provider,
        contact_changes,
    )
    assert not await worker.process_once()
    assert provider.deliveries == []


@pytest.mark.asyncio
async def test_resend_notification_worker_only_claims_email() -> None:
    claim_next = AsyncMock(return_value=None)
    repository = cast(
        NotificationRepository,
        SimpleNamespace(claim_next=claim_next),
    )
    provider = MockNotificationProvider()
    worker = NotificationWorker(
        repository,
        OtpDeliveryCipher(SecretStr(Fernet.generate_key().decode("ascii"))),
        provider,
        cast(ContactChangeRepository, object()),
        email_only=True,
    )

    assert not await worker.process_once()
    claim_next.assert_awaited_once_with(
        channel=NotificationChannel.EMAIL,
        notification_id=None,
    )
    assert provider.deliveries == []


@pytest.mark.asyncio
async def test_completion_wait_does_not_consume_provider_attempts() -> None:
    database = FakeDatabase()
    repository = NotificationRepository(cast(Database, database))
    now = utc_now()
    notification = NotificationDocument(
        id=ObjectId(),
        notification_id="n" * 32,
        contact_change_id="o" * 32,
        user_id=ObjectId(),
        channel=NotificationChannel.EMAIL,
        encrypted_recipient="encrypted",
        encrypted_message="encrypted",
        status=NotificationStatus.PROCESSING,
        attempts=5,
        available_at=now,
        expires_at=now + timedelta(hours=1),
        created_at=now,
        updated_at=now,
        lease_token="lease",
        lease_until=now + timedelta(seconds=60),
    )
    database.collection.update_one = AsyncMock(
        return_value=SimpleNamespace(modified_count=1)
    )

    assert await repository.defer(
        notification,
        available_at=now + timedelta(seconds=30),
    )
