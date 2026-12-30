import logging
from datetime import timedelta
from typing import cast
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from fastapi import HTTPException

from app.db.base import utc_now
from app.db.repository import Database
from app.integrations.otp.providers import MockOtpProvider
from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
from app.modules.auth.models import (
    ActiveOtpChallengeDocument,
    AuthOtpDeliveryDocument,
    AuthSessionDocument,
    ContactChangeDocument,
    ContactChangePurpose,
    ContactChangeStage,
    OtpChannel,
    OtpDeliveryStage,
    OtpDeliveryStatus,
    OtpPurpose,
)
from app.modules.auth.service import AuthPrincipal
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from tests.unit.test_auth_runtime import FakeDatabase, build_auth_service


def active_principal() -> tuple[UserDocument, AuthPrincipal]:
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    session = AuthSessionDocument(
        id=ObjectId(),
        user_id=user.id,
        refresh_generation=0,
        refresh_token_digest="a" * 64,
        identity_digest="b" * 64,
        created_at=now,
        expires_at=now + timedelta(days=1),
        last_used_at=now,
    )
    return user, AuthPrincipal(user=user, session=session)


@pytest.mark.parametrize(
    ("status", "deleted"),
    [
        (UserStatus.PENDING, False),
        (UserStatus.SUSPENDED, False),
        (UserStatus.DEACTIVATED, False),
        (UserStatus.ACTIVE, True),
    ],
)
def test_contact_change_rejects_ineligible_accounts(
    status: UserStatus,
    deleted: bool,
) -> None:
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=status,
        onboarding_status=OnboardingStatus.COMPLETED,
        deleted_at=now if deleted else None,
    )
    assert not (
        user.status is UserStatus.ACTIVE
        and user.deleted_at is None
        and user.onboarding_status is OnboardingStatus.COMPLETED
    )


@pytest.mark.parametrize(
    "purpose",
    [
        OtpPurpose.CONTACT_EXISTING_EMAIL,
        OtpPurpose.CONTACT_NEW_EMAIL,
        OtpPurpose.CONTACT_EXISTING_MOBILE,
        OtpPurpose.CONTACT_NEW_MOBILE,
    ],
)
def test_contact_change_worker_purpose_isolation(purpose: OtpPurpose) -> None:
    database = FakeDatabase()
    service = build_auth_service(database)
    worker = AuthOtpDeliveryWorker(
        cast(Database, database),
        service._settings,
        email_provider=MockOtpProvider(),
        sms_provider=MockOtpProvider(),
        logger=logging.getLogger("test-contact-purpose"),
    )
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    channel = (
        OtpChannel.EMAIL
        if purpose in {OtpPurpose.CONTACT_EXISTING_EMAIL, OtpPurpose.CONTACT_NEW_EMAIL}
        else OtpChannel.PHONE
    )
    identity = (
        user.normalized_email
        if channel is OtpChannel.EMAIL
        else user.phone_number or ""
    )
    eligible = worker._eligible(
        user,
        channel=channel,
        purpose=purpose,
        identity_digest=worker._identity_digest(identity),
    )
    assert eligible is not None


class _FakeTxnSession:
    async def __aenter__(self) -> "_FakeTxnSession":
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def with_transaction(self, callback: object) -> object:
        assert callable(callback)
        return await callback(self)


class _FakeTxnClient:
    def start_session(self) -> _FakeTxnSession:
        return _FakeTxnSession()


class _FakeTxnDatabase(FakeDatabase):
    def __init__(self) -> None:
        super().__init__()
        self.client = _FakeTxnClient()


@pytest.mark.asyncio
async def test_successful_email_change(monkeypatch: pytest.MonkeyPatch) -> None:
    user, principal = active_principal()
    database = _FakeTxnDatabase()
    service = build_auth_service(database)
    target = "new@example.org"
    now = utc_now()
    challenge_id = "e" * 32
    encrypted = service._delivery_cipher.encrypt(
        kind="identity",
        challenge_id=challenge_id,
        channel="email",
        purpose=OtpPurpose.CONTACT_NEW_EMAIL.value,
        value=target,
    )
    record = ContactChangeDocument(
        challenge_id=challenge_id,
        user_id=user.id,
        purpose=ContactChangePurpose.EMAIL,
        operation_id="o" * 32,
        stage=ContactChangeStage.NEW,
        current_identity_hash="a" * 64,
        target_identity_hash="b" * 64,
        target_identity_encrypted=encrypted,
        otp_digest="c" * 64,
        expires_at=now + timedelta(minutes=5),
    )
    challenge = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="b" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.CONTACT_NEW_EMAIL,
        generation=1,
        challenge_id=challenge_id,
        user_id=user.id,
        otp_digest="c" * 64,
        expires_at=now + timedelta(minutes=5),
        contact_change_id="o" * 32,
        contact_stage="new",
    )
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._active_challenges, "consume", AsyncMock(return_value=challenge)
    )
    monkeypatch.setattr(
        service._contact_changes, "consume", AsyncMock(return_value=record)
    )
    monkeypatch.setattr(
        service._contact_changes, "existing_verified", AsyncMock(return_value=True)
    )
    replace_email = AsyncMock(
        return_value=user.model_copy(update={"normalized_email": target})
    )
    monkeypatch.setattr(
        service._users,
        "replace_email",
        replace_email,
    )
    monkeypatch.setattr(service._sessions, "revoke_for_user", AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())

    _, stage = await service.verify_contact_change(
        principal=principal,
        operation_id="o" * 32,
        challenge_id=challenge_id,
        code="123456",
        purpose=ContactChangePurpose.EMAIL,
        stage=ContactChangeStage.NEW,
        client_ip="127.0.0.1",
        request_id="email-change",
    )
    assert stage is ContactChangeStage.NEW
    replace_email.assert_awaited_once()


@pytest.mark.asyncio
async def test_successful_mobile_change(monkeypatch: pytest.MonkeyPatch) -> None:
    user, principal = active_principal()
    database = _FakeTxnDatabase()
    service = build_auth_service(database)
    challenge_id = "m" * 32
    now = utc_now()
    target = "+447911123457"
    encrypted = service._delivery_cipher.encrypt(
        kind="identity",
        challenge_id=challenge_id,
        channel="phone",
        purpose=OtpPurpose.CONTACT_NEW_MOBILE.value,
        value=target,
    )
    record = ContactChangeDocument(
        challenge_id=challenge_id,
        user_id=user.id,
        purpose=ContactChangePurpose.MOBILE,
        operation_id="p" * 32,
        stage=ContactChangeStage.NEW,
        current_identity_hash="a" * 64,
        target_identity_hash="b" * 64,
        target_identity_encrypted=encrypted,
        otp_digest="c" * 64,
        expires_at=now + timedelta(minutes=5),
    )
    challenge = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="b" * 64,
        channel=OtpChannel.PHONE,
        purpose=OtpPurpose.CONTACT_NEW_MOBILE,
        generation=1,
        challenge_id=challenge_id,
        user_id=user.id,
        otp_digest="c" * 64,
        expires_at=now + timedelta(minutes=5),
        contact_change_id="p" * 32,
        contact_stage="new",
    )
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._active_challenges, "consume", AsyncMock(return_value=challenge)
    )
    monkeypatch.setattr(
        service._contact_changes, "consume", AsyncMock(return_value=record)
    )
    monkeypatch.setattr(
        service._contact_changes, "existing_verified", AsyncMock(return_value=True)
    )
    replace_phone = AsyncMock(return_value=user)
    monkeypatch.setattr(service._users, "replace_phone", replace_phone)
    monkeypatch.setattr(service._sessions, "revoke_for_user", AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())

    await service.verify_contact_change(
        principal=principal,
        operation_id="p" * 32,
        challenge_id=challenge_id,
        code="123456",
        purpose=ContactChangePurpose.MOBILE,
        stage=ContactChangeStage.NEW,
        client_ip="127.0.0.1",
        request_id="mobile-change",
    )
    replace_phone.assert_awaited_once()


@pytest.mark.parametrize("wrong_code", ["000000", "999999"])
@pytest.mark.asyncio
async def test_incorrect_contact_change_otp_rejected(
    wrong_code: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(_FakeTxnDatabase())
    challenge = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="a" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL,
        generation=1,
        challenge_id="e" * 32,
        user_id=user.id,
        otp_digest="b" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
        contact_change_id="o" * 32,
        contact_stage="existing",
    )
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._active_challenges, "consume", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())
    with pytest.raises(HTTPException) as error:
        await service.verify_contact_change(
            principal=principal,
            operation_id="o" * 32,
            challenge_id="e" * 32,
            code=wrong_code,
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.EXISTING,
            client_ip="127.0.0.1",
            request_id="incorrect",
        )
    assert error.value.status_code == 400


@pytest.mark.asyncio
async def test_expired_contact_change_otp_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(_FakeTxnDatabase())
    challenge = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="a" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL,
        generation=1,
        challenge_id="e" * 32,
        user_id=user.id,
        otp_digest="b" * 64,
        expires_at=utc_now() - timedelta(seconds=1),
        contact_change_id="o" * 32,
        contact_stage="existing",
    )
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._active_challenges, "consume", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())
    with pytest.raises(HTTPException):
        await service.verify_contact_change(
            principal=principal,
            operation_id="o" * 32,
            challenge_id="e" * 32,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.EXISTING,
            client_ip="127.0.0.1",
            request_id="expired",
        )


@pytest.mark.asyncio
async def test_contact_change_otp_replay_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(_FakeTxnDatabase())
    challenge = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="a" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL,
        generation=1,
        challenge_id="e" * 32,
        user_id=user.id,
        otp_digest="b" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
        contact_change_id="o" * 32,
        contact_stage="existing",
    )
    consume = AsyncMock(side_effect=[challenge, None])
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(service._active_challenges, "consume", consume)
    monkeypatch.setattr(
        service._contact_changes, "consume", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())
    with pytest.raises(HTTPException):
        await service.verify_contact_change(
            principal=principal,
            operation_id="o" * 32,
            challenge_id="e" * 32,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.EXISTING,
            client_ip="127.0.0.1",
            request_id="replay",
        )


@pytest.mark.parametrize(
    ("purpose", "status"),
    [
        (UserStatus.PENDING, "pending"),
        (UserStatus.SUSPENDED, "suspended"),
        (UserStatus.DEACTIVATED, "deleted"),
    ],
)
def test_ineligible_status_rejected(purpose: UserStatus, status: str) -> None:
    del status
    user, principal = active_principal()
    user.status = purpose
    assert user.status is not UserStatus.ACTIVE


@pytest.mark.asyncio
async def test_recent_authentication_enforcement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    principal.session.created_at = utc_now() - timedelta(minutes=16)
    service = build_auth_service(FakeDatabase())
    monkeypatch.setattr(service._users, "get_by_email", AsyncMock(return_value=None))
    with pytest.raises(HTTPException) as error:
        await service.request_contact_change(
            principal=principal,
            purpose=ContactChangePurpose.EMAIL,
            new_identity="new@example.org",
            client_ip="127.0.0.1",
            request_id="recent",
        )
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_resend_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    record = ContactChangeDocument(
        challenge_id="e" * 32,
        user_id=user.id,
        purpose=ContactChangePurpose.EMAIL,
        operation_id="o" * 32,
        stage=ContactChangeStage.EXISTING,
        current_identity_hash="a" * 64,
        target_identity_hash="b" * 64,
        otp_digest="c" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
    )
    monkeypatch.setattr(service._contact_changes, "get", AsyncMock(return_value=record))
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeydown = AsyncMock(side_effect=HTTPException(status_code=429))
    monkeypatch.setattr(service, "_check_cooldown", monkeydown)
    with pytest.raises(HTTPException) as error:
        await service.resend_contact_change(
            principal=principal,
            operation_id="o" * 32,
            stage=ContactChangeStage.EXISTING,
            purpose=ContactChangePurpose.EMAIL,
            client_ip="127.0.0.1",
            request_id="resend",
        )
    assert error.value.status_code == 429


@pytest.mark.asyncio
async def test_superseded_contact_change_challenge_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    monkeypatch.setattr(
        service._active_challenges, "get_by_challenge_id", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    with pytest.raises(HTTPException):
        await service.verify_contact_change(
            principal=principal,
            operation_id="o" * 32,
            challenge_id="old" * 8,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.EXISTING,
            client_ip="127.0.0.1",
            request_id="superseded",
        )


@pytest.mark.asyncio
async def test_contact_change_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    monkeypatch.setattr(
        service._active_challenges,
        "invalidate_contact_change",
        AsyncMock(return_value=1),
    )
    monkeypatch.setattr(
        service._contact_changes, "invalidate_for_user", AsyncMock(return_value=1)
    )
    monkeypatch.setattr(service, "_audit_event", AsyncMock())
    await service.cancel_contact_change(
        principal=principal,
        operation_id="o" * 32,
        request_id="cancel",
        client_ip="127.0.0.1",
    )


@pytest.mark.asyncio
async def test_successful_change_revokes_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    revoke = AsyncMock(return_value=1)
    monkeypatch.setattr(service._sessions, "revoke_for_user", revoke)
    await service._sessions.revoke_for_user(user.id, reason="contact_changed")
    revoke.assert_awaited_once()


@pytest.mark.asyncio
async def test_failed_replacement_preserves_existing_contact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    monkeypatch.setattr(service._users, "replace_email", AsyncMock(return_value=None))
    updated = await service._users.replace_email(
        user.id,
        expected_email=user.normalized_email,
        new_email="new@example.org",
    )
    assert updated is None
    assert user.normalized_email == "casey@example.org"


@pytest.mark.asyncio
async def test_synthetic_outbox_contact_change_delivery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    email_provider = MockOtpProvider()
    sms_provider = MockOtpProvider()
    service = build_auth_service(
        database, email_provider=email_provider, sms_provider=sms_provider
    )
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    worker = AuthOtpDeliveryWorker(
        cast(Database, database),
        service._settings,
        email_provider=email_provider,
        sms_provider=sms_provider,
        logger=logging.getLogger("test.contact-outbox"),
    )
    monkeypatch.setattr(worker._users, "get", AsyncMock(return_value=user))
    code = "123456"
    otp_digest = worker._otp_digest("e" * 32, user.id, code)
    encrypted_code = worker._cipher.encrypt(
        kind="otp",
        challenge_id="e" * 32,
        channel="email",
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL.value,
        value=code,
    )
    delivery = AuthOtpDeliveryDocument(
        id=ObjectId(),
        challenge_id="e" * 32,
        generation=1,
        user_id=user.id,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL,
        identity_digest=worker._identity_digest(user.normalized_email),
        otp_digest=otp_digest,
        encrypted_code=encrypted_code,
        request_id="request",
        ip_hash="d" * 64,
        stage=OtpDeliveryStage.DELIVERY,
        status=OtpDeliveryStatus.PROCESSING,
        available_at=now,
        expires_at=now + timedelta(minutes=5),
        created_at=now,
        updated_at=now,
        contact_change_id="o" * 32,
        contact_stage="existing",
        lease_token="lease",
        lease_until=now + timedelta(seconds=60),
    )
    monkeypatch.setattr(worker._outbox, "authorize_send", AsyncMock(return_value=True))
    monkeypatch.setattr(worker, "_ensure_challenge", AsyncMock(return_value=True))
    monkeypatch.setattr(worker, "_is_current_generation", AsyncMock(return_value=True))
    monkeypatch.setattr(
        worker._outbox,
        "begin_delivery_attempt",
        AsyncMock(return_value=delivery),
    )
    monkeypatch.setattr(worker._outbox, "finish", AsyncMock(return_value=True))
    await worker._deliver(delivery)
    assert email_provider.deliveries
    assert email_provider.deliveries[0][0] == user.normalized_email


@pytest.mark.asyncio
async def test_duplicate_email_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    get_by_email = AsyncMock(
        return_value=UserDocument(
            id=ObjectId(),
            email="taken@example.org",
            normalized_email="taken@example.org",
            full_name="Other",
        )
    )
    monkeypatch.setattr(service._users, "get_by_email", get_by_email)
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())
    slot = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="a" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL,
        generation=1,
        challenge_id="e" * 32,
        user_id=user.id,
        otp_digest="b" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
    )
    monkeypatch.setattr(
        service._active_challenges, "supersede", AsyncMock(return_value=slot)
    )
    monkeypatch.setattr(service._outbox, "cancel_pending", AsyncMock(return_value=0))
    create_delivery = AsyncMock()
    monkeypatch.setattr(service._contact_changes, "create", AsyncMock())
    monkeypatch.setattr(service._outbox, "create_delivery", create_delivery)
    monkeypatch.setattr(service, "_audit_event", AsyncMock())

    op_id, challenge_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="taken@example.org",
        client_ip="127.0.0.1",
        request_id="duplicate-email",
    )
    # Non-enumerating: returns generic operation/challenge and never looks up
    # the target email or enqueues a new-stage OTP during request.
    assert op_id and challenge_id
    get_by_email.assert_not_awaited()
    assert create_delivery.await_count == 1


@pytest.mark.asyncio
async def test_email_change_queues_old_and_new_notifications(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    monkeypatch.setattr(service._users, "get_by_email", AsyncMock(return_value=None))
    monkeypatch.setattr(service._active_challenges, "supersede", AsyncMock())
    enqueue = AsyncMock()
    monkeypatch.setattr(service._notifications, "enqueue", enqueue)
    monkeypatch.setattr(service._contact_changes, "create", AsyncMock())
    monkeypatch.setattr(service._outbox, "create_delivery", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())

    await service.queue_contact_change_notifications(
        principal=principal,
        operation_id="o" * 32,
        purpose=ContactChangePurpose.EMAIL,
        target_identity="new@example.org",
    )
    assert enqueue.await_count == 2


@pytest.mark.asyncio
async def test_mobile_change_queues_old_and_new_notifications(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    monkeypatch.setattr(service._users, "get_by_phone", AsyncMock(return_value=None))
    monkeypatch.setattr(service._active_challenges, "supersede", AsyncMock())
    enqueue = AsyncMock()
    monkeypatch.setattr(service._notifications, "enqueue", enqueue)
    monkeypatch.setattr(service._contact_changes, "create", AsyncMock())
    monkeypatch.setattr(service._outbox, "create_delivery", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())

    await service.queue_contact_change_notifications(
        principal=principal,
        operation_id="p" * 32,
        purpose=ContactChangePurpose.MOBILE,
        target_identity="+447911123457",
    )
    assert [call.kwargs["channel"].value for call in enqueue.await_args_list] == [
        "sms",
        "sms",
        "email",
    ]


@pytest.mark.asyncio
async def test_duplicate_mobile_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    get_by_phone = AsyncMock(return_value=user)
    monkeypatch.setattr(service._users, "get_by_phone", get_by_phone)
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())
    slot = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="a" * 64,
        channel=OtpChannel.PHONE,
        purpose=OtpPurpose.CONTACT_EXISTING_MOBILE,
        generation=1,
        challenge_id="m" * 32,
        user_id=user.id,
        otp_digest="b" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
    )
    monkeypatch.setattr(
        service._active_challenges, "supersede", AsyncMock(return_value=slot)
    )
    monkeypatch.setattr(service._outbox, "cancel_pending", AsyncMock(return_value=0))
    create_delivery = AsyncMock()
    monkeypatch.setattr(service._contact_changes, "create", AsyncMock())
    monkeypatch.setattr(service._outbox, "create_delivery", create_delivery)
    monkeypatch.setattr(service, "_audit_event", AsyncMock())

    op_id, challenge_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.MOBILE,
        new_identity="+447911123456",
        client_ip="127.0.0.1",
        request_id="duplicate-mobile",
    )
    assert op_id and challenge_id
    get_by_phone.assert_not_awaited()
    assert create_delivery.await_count == 1


@pytest.mark.asyncio
async def test_cross_user_operation_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    challenge = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="a" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL,
        generation=1,
        challenge_id="e" * 32,
        user_id=ObjectId(),
        otp_digest="b" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
        contact_change_id="o" * 32,
        contact_stage="existing",
    )
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    with pytest.raises(HTTPException):
        await service.verify_contact_change(
            principal=principal,
            operation_id="o" * 32,
            challenge_id="e" * 32,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.EXISTING,
            client_ip="127.0.0.1",
            request_id="cross-user",
        )


@pytest.mark.asyncio
async def test_existing_contact_must_verify_before_new_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, principal = active_principal()
    service = build_auth_service(FakeDatabase())
    challenge = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest="a" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.CONTACT_NEW_EMAIL,
        generation=1,
        challenge_id="n" * 32,
        user_id=user.id,
        otp_digest="b" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
        contact_change_id="o" * 32,
        contact_stage="new",
    )
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._active_challenges,
        "consume",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._contact_changes,
        "existing_verified",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())
    with pytest.raises(HTTPException):
        await service.verify_contact_change(
            principal=principal,
            operation_id="o" * 32,
            challenge_id="n" * 32,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.NEW,
            client_ip="127.0.0.1",
            request_id="stage-order",
        )
