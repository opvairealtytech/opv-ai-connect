"""Phase D2 security, SMS quota, circuit breaker, and audit flood tests."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic import SecretStr

from app.core.config import Settings
from app.db.base import utc_now
from app.integrations.otp.providers import MockOtpProvider
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
from app.modules.auth.models import (
    AuthOtpDeliveryDocument,
    ContactChangePurpose,
    ContactChangeStage,
    OtpChannel,
    OtpDeliveryStage,
    OtpDeliveryStatus,
    OtpPurpose,
)
from app.modules.auth.sms_guard import SmsDeliveryGuard
from app.modules.notifications.models import (
    NotificationChannel,
    NotificationDocument,
    NotificationStatus,
)
from app.modules.notifications.providers import MockNotificationProvider
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.worker import NotificationWorker
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from tests.unit.test_contact_change_abuse_protection import (
    _build_abuse_env,
    _RateLimitInMemoryCollection,
)
from tests.unit.test_contact_change_atomicity import InMemoryDatabase


def _make_settings(**overrides: Any) -> Settings:
    key = Fernet.generate_key().decode("ascii")
    defaults: dict[str, Any] = {
        "environment": "testing",
        "auth_enabled": True,
        "auth_jwt_secret": SecretStr("j" * 40),
        "auth_otp_secret": SecretStr("o" * 40),
        "auth_delivery_encryption_key": SecretStr(key),
        "auth_email_provider": "mock",
        "auth_sms_provider": "mock",
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


def _make_guard_db() -> InMemoryDatabase:
    database = InMemoryDatabase(transactional=True)
    database.store["auth_rate_limits"] = []
    database._collections["auth_rate_limits"] = _RateLimitInMemoryCollection(
        database.store,
        "auth_rate_limits",
        session_log=database.session_log,
    )
    return database


@pytest.mark.asyncio
async def test_sms_guard_enforces_destination_hourly_and_daily_quotas() -> None:
    database = _make_guard_db()
    settings = _make_settings(
        auth_sms_hourly_destination_max=2,
        auth_sms_daily_destination_max=3,
    )
    guard = SmsDeliveryGuard(cast(Any, database), settings)
    user_id = ObjectId()

    assert await guard.consume_quota(phone_number="+447911123456", user_id=user_id) == (
        True,
        None,
    )
    assert await guard.consume_quota(phone_number="+447911123456", user_id=user_id) == (
        True,
        None,
    )
    allowed, reason = await guard.consume_quota(
        phone_number="+447911123456", user_id=user_id
    )
    assert not allowed
    assert reason == "sms_destination_quota_exceeded"


@pytest.mark.asyncio
async def test_sms_guard_enforces_account_hourly_and_daily_quotas() -> None:
    database = _make_guard_db()
    settings = _make_settings(
        auth_sms_hourly_destination_max=10,
        auth_sms_daily_destination_max=10,
        auth_sms_hourly_account_max=2,
        auth_sms_daily_account_max=5,
    )
    guard = SmsDeliveryGuard(cast(Any, database), settings)
    user_id = ObjectId()

    assert await guard.consume_quota(phone_number="+447911123451", user_id=user_id) == (
        True,
        None,
    )
    assert await guard.consume_quota(phone_number="+447911123452", user_id=user_id) == (
        True,
        None,
    )
    allowed, reason = await guard.consume_quota(
        phone_number="+447911123453", user_id=user_id
    )
    assert not allowed
    assert reason == "sms_account_quota_exceeded"


@pytest.mark.asyncio
async def test_sms_guard_global_circuit_breaker_and_concurrency() -> None:
    database = _make_guard_db()
    settings = _make_settings(
        auth_sms_global_hourly_max=3,
        auth_sms_global_daily_max=10,
        auth_sms_hourly_destination_max=10,
        auth_sms_hourly_account_max=10,
    )
    guard = SmsDeliveryGuard(cast(Any, database), settings)

    results = await asyncio.gather(
        *[
            guard.consume_quota(
                phone_number=f"+4479111234{idx:02d}", user_id=ObjectId()
            )
            for idx in range(8)
        ]
    )
    allowed_count = sum(1 for allowed, _ in results if allowed)
    blocked_reasons = {reason for allowed, reason in results if not allowed}
    assert allowed_count == 3
    assert blocked_reasons == {"sms_circuit_breaker_open"}


@pytest.mark.asyncio
async def test_sms_guard_country_allowlist_blocks_without_consuming_quota() -> None:
    database = _make_guard_db()
    settings = _make_settings(auth_sms_allowed_countries=("GB",))
    guard = SmsDeliveryGuard(cast(Any, database), settings)

    allowed, reason = await guard.consume_quota(
        phone_number="+14155552671", user_id=ObjectId()
    )
    assert not allowed
    assert reason == "sms_country_blocked"
    # No quota counter rows were created for a country-blocked destination.
    assert database.store["auth_rate_limits"] == []
    # Guernsey shares +44 with GB but must not inherit its permission.
    assert not guard.is_country_allowed("+447911123456")
    assert await guard.consume_quota(
        phone_number="+447400123456", user_id=ObjectId()
    ) == (True, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["blocked", "ambiguous", "superseded", "stale", "retryable", "accepted"]
)
async def test_otp_worker_sms_delivery(
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    database = _make_guard_db()
    settings = _make_settings(
        auth_sms_allowed_countries=("GB" if case == "blocked" else "US",)
    )
    sms_provider = MockOtpProvider()
    guard = SmsDeliveryGuard(cast(Any, database), settings)
    worker = AuthOtpDeliveryWorker(
        cast(Any, database),
        settings,
        email_provider=MockOtpProvider(),
        sms_provider=sms_provider,
        logger=logging.getLogger("test-sms-guard-worker"),
        sms_guard=guard,
    )
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="person@example.org",
        normalized_email="person@example.org",
        full_name="Person",
        email_verified_at=now,
        phone_number="+14155552671",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    challenge_id = "c" * 32
    code = "123456"
    delivery = AuthOtpDeliveryDocument(
        id=ObjectId(),
        challenge_id=challenge_id,
        generation=1,
        user_id=user.id,
        channel=OtpChannel.PHONE,
        purpose=OtpPurpose.LOGIN_PHONE,
        identity_digest=worker._identity_digest("+14155552671"),
        otp_digest=worker._otp_digest(challenge_id, user.id, code),
        encrypted_code=worker._cipher.encrypt(
            kind="otp",
            challenge_id=challenge_id,
            channel="phone",
            purpose=OtpPurpose.LOGIN_PHONE.value,
            value=code,
        ),
        delivery_attempts=1,
        request_id="req-sms-blocked",
        ip_hash="a" * 64,
        stage=OtpDeliveryStage.DELIVERY,
        status=OtpDeliveryStatus.PROCESSING,
        available_at=now,
        expires_at=now + timedelta(minutes=5),
        created_at=now,
        updated_at=now,
        lease_token="lease",
        lease_until=now + timedelta(seconds=60),
    )
    monkeypatch.setattr(worker._users, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(worker, "_ensure_challenge", AsyncMock(return_value=True))
    monkeypatch.setattr(worker, "_is_current_generation", AsyncMock(return_value=True))
    monkeypatch.setattr(
        worker._outbox, "begin_delivery_attempt", AsyncMock(return_value=delivery)
    )
    finish = AsyncMock(return_value=True)
    monkeypatch.setattr(worker._outbox, "finish", finish)
    invalidate = AsyncMock(return_value=True)
    monkeypatch.setattr(worker._challenges, "invalidate", invalidate)

    send = AsyncMock(wraps=sms_provider.send)
    if case == "ambiguous":
        send.side_effect = TimeoutError()
    sms_provider.failure = case == "retryable"
    monkeypatch.setattr(sms_provider, "send", send)
    monkeypatch.setattr(
        worker._outbox, "authorize_send", AsyncMock(return_value=case != "stale")
    )
    retry = AsyncMock()
    monkeypatch.setattr(worker._outbox, "retry", retry)
    if case == "superseded":
        monkeypatch.setattr(
            worker, "_is_current_generation", AsyncMock(side_effect=[True, False])
        )
    await worker._deliver(delivery)
    assert send.await_count == int(case in {"accepted", "retryable", "ambiguous"})
    assert retry.await_count == int(case == "retryable")
    if case in {"stale", "retryable"}:
        finish.assert_not_awaited()
        invalidate.assert_not_awaited()
        return
    if case != "blocked":
        finish.assert_awaited_once()
        assert finish.await_args is not None
        assert (
            finish.await_args.kwargs["status"]
            == {
                "accepted": OtpDeliveryStatus.SENT,
                "superseded": OtpDeliveryStatus.SUPPRESSED,
                "ambiguous": OtpDeliveryStatus.FAILED,
            }[case]
        )
        assert invalidate.await_count == int(case == "ambiguous")
        return
    assert sms_provider.deliveries == []
    finish.assert_awaited_once()
    invalidate.assert_awaited_once()
    assert any(
        e["reason_code"] == "sms_country_blocked"
        for e in database.store["auth_audit_events"]
    )


@pytest.mark.asyncio
async def test_notification_worker_defers_sms_when_global_quota_exhausted() -> None:
    database = _make_guard_db()
    settings = _make_settings(auth_sms_global_hourly_max=1)
    assert settings.auth_delivery_encryption_key is not None
    cipher = OtpDeliveryCipher(settings.auth_delivery_encryption_key)
    guard = SmsDeliveryGuard(cast(Any, database), settings)
    # Exhaust the global hourly SMS quota.
    assert await guard.consume_quota(phone_number="+447911123456") == (True, None)

    notification_id = "n" * 32
    now = datetime.now(UTC)
    notification = NotificationDocument(
        id=ObjectId(),
        notification_id=notification_id,
        contact_change_id="o" * 32,
        user_id=ObjectId(),
        channel=NotificationChannel.SMS,
        encrypted_recipient=cipher.encrypt(
            kind="identity",
            challenge_id=notification_id,
            channel="sms",
            purpose="security_notification_recipient",
            value="+447911123457",
        ),
        encrypted_message=cipher.encrypt(
            kind="identity",
            challenge_id=notification_id,
            channel="sms",
            purpose="security_notification_message",
            value="Contact changed",
        ),
        status=NotificationStatus.PROCESSING,
        attempts=0,
        available_at=now,
        expires_at=now + timedelta(hours=1),
        created_at=now,
        updated_at=now,
        lease_token="lease",
        lease_until=now + timedelta(seconds=60),
    )
    defer = AsyncMock(return_value=True)
    repository = cast(
        NotificationRepository,
        SimpleNamespace(
            claim_next=AsyncMock(return_value=notification),
            defer=defer,
            finish=AsyncMock(return_value=True),
            retry=AsyncMock(return_value=True),
        ),
    )
    contact_changes = cast(
        ContactChangeRepository,
        SimpleNamespace(is_completed=AsyncMock(return_value=True)),
    )
    audit = SimpleNamespace(append=AsyncMock())
    provider = MockNotificationProvider()
    worker = NotificationWorker(
        repository,
        cipher,
        provider,
        contact_changes,
        audit=cast(Any, audit),
        sms_guard=guard,
    )

    assert await worker.process_once()
    assert provider.deliveries == []
    defer.assert_awaited_once()
    assert defer.await_args is not None
    assert defer.await_args.kwargs["available_at"] == now.replace(
        minute=0, second=0, microsecond=0
    ) + timedelta(hours=1)
    audit.append.assert_awaited_once()
    assert audit.append.await_args.kwargs["reason_code"] == "sms_circuit_breaker_open"


@pytest.mark.asyncio
async def test_unknown_challenge_ids_share_fixed_rate_limit_bucket() -> None:
    database, _user, _principal, service = _build_abuse_env()
    for idx in range(5):
        with pytest.raises(HTTPException) as exc:
            await service.verify_otp(
                challenge_id=f"random-unknown-{idx:020d}",
                code="123456",
                client_ip="127.0.0.1",
                request_id=f"req-unk-{idx}",
            )
        assert exc.value.status_code == 400

    unknown_identity_rows = [
        r
        for r in database.store["auth_rate_limits"]
        if r["scope"] == "otp_verify_unknown:identity"
    ]
    assert len(unknown_identity_rows) == 1
    assert unknown_identity_rows[0]["count"] == 5


@pytest.mark.asyncio
async def test_sustained_rate_limit_abuse_bounds_audit_writes() -> None:
    database, _user, _principal, service = _build_abuse_env()
    max_audits = service._settings.auth_audit_rate_limit_max_per_window
    for idx in range(service._settings.auth_rate_limit_identity_max + max_audits + 10):
        try:
            await service._check_rate_limits(
                scope="flood_test",
                identity="victim@example.org",
                client_ip="127.0.0.1",
                request_id=f"req-flood-{idx}",
            )
        except HTTPException:
            pass

    rl_audits = [
        e
        for e in database.store["auth_audit_events"]
        if e["event_type"] == AuthAuditEventType.RATE_LIMIT_EXCEEDED.value
    ]
    assert len(rl_audits) == max_audits


@pytest.mark.asyncio
async def test_existing_stage_consumption_rolls_back_on_new_stage_failure() -> None:
    database, _user, principal, service = _build_abuse_env()
    op_id, ch_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="next@example.org",
        client_ip="127.0.0.1",
        request_id="req-atomic-stage-1",
    )
    existing_delivery = database.store["auth_otp_delivery_outbox"][0]
    code = service._delivery_cipher.decrypt(
        existing_delivery["encrypted_code"],
        kind="otp",
        challenge_id=ch_id,
        channel="email",
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL.value,
    )

    def fail_new_outbox(_col: str, doc: dict[str, Any]) -> None:
        if doc.get("contact_stage") == ContactChangeStage.NEW.value:
            raise RuntimeError("simulated new-stage enqueue failure")

    database._collections["auth_otp_delivery_outbox"]._on_insert = fail_new_outbox

    with pytest.raises(RuntimeError, match="simulated new-stage enqueue failure"):
        await service.verify_contact_change_by_challenge(
            principal=principal,
            operation_id=op_id,
            challenge_id=ch_id,
            code=code,
            client_ip="127.0.0.1",
            request_id="req-atomic-stage-2",
        )

    # Existing-stage consumption rolled back cleanly so user is never stranded.
    assert database.store["auth_otp_active_challenges"][0]["consumed_at"] is None
    assert database.store["auth_contact_change_challenges"][0]["consumed_at"] is None
    assert len(database.store["auth_contact_change_challenges"]) == 1
    assert len(database.store["auth_otp_delivery_outbox"]) == 1
