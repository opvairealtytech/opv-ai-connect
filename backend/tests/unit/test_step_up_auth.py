"""Pre-launch security regression tests for step-up authentication."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, cast

import pytest
from bson import ObjectId
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.db.base import utc_now
from app.db.initialization import COLLECTION_VALIDATORS
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.dependencies import get_completed_principal, require_recent_auth
from app.modules.auth.models import (
    AuthSessionDocument,
    OtpChannel,
    OtpPurpose,
)
from app.modules.auth.service import AuthPrincipal
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from tests.unit.test_auth_runtime import build_auth_service
from tests.unit.test_contact_change_abuse_protection import (
    _RateLimitInMemoryCollection,
)
from tests.unit.test_contact_change_atomicity import InMemoryDatabase


def _build_step_up_env() -> tuple[
    InMemoryDatabase, UserDocument, AuthSessionDocument, AuthPrincipal, Any
]:
    database = InMemoryDatabase(transactional=True)
    for name in (
        "auth_rate_limits",
        "auth_otp_active_challenges",
        "auth_otp_delivery_outbox",
        "auth_sessions",
        "auth_audit_events",
        "users",
    ):
        database.store.setdefault(name, [])
        database._collections[name] = _RateLimitInMemoryCollection(
            database.store,
            name,
            session_log=database.session_log,
        )
    service = build_auth_service(cast(Any, database))
    now = datetime.now(UTC)
    user = UserDocument(
        id=ObjectId(),
        email="owner@example.org",
        normalized_email="owner@example.org",
        full_name="Owner User",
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
        identity_digest=service._user_identity_digest(user),
        created_at=now - timedelta(minutes=30),
        expires_at=now + timedelta(days=1),
        last_used_at=now,
        last_reauthenticated_at=None,
    )
    database.store["users"].append(user.to_bson())
    database.store["auth_sessions"].append(session.to_bson())
    principal = AuthPrincipal(user=user, session=session, scope="full")
    return database, user, session, principal, service


def _decrypt_code(service: Any, database: InMemoryDatabase, challenge_id: str) -> str:
    delivery = next(
        d
        for d in database.store["auth_otp_delivery_outbox"]
        if d["challenge_id"] == challenge_id
    )
    return str(
        service._delivery_cipher.decrypt(
            delivery["encrypted_code"],
            kind="otp",
            challenge_id=challenge_id,
            channel=delivery["channel"],
            purpose=delivery["purpose"],
        )
    )


@pytest.mark.asyncio
async def test_step_up_reauthenticates_exact_session_and_emits_audit() -> None:
    database, _user, session, principal, service = _build_step_up_env()

    # Stale session rejected before step-up.
    with pytest.raises(HTTPException) as stale_exc:
        service._require_recent_auth(principal)
    assert stale_exc.value.status_code == 401

    challenge_id = await service.request_step_up_otp(
        principal=principal,
        channel=OtpChannel.EMAIL,
        client_ip="127.0.0.1",
        request_id="req-step-up-1",
    )
    code = _decrypt_code(service, database, challenge_id)
    updated_session = await service.verify_step_up_otp(
        principal=principal,
        challenge_id=challenge_id,
        code=code,
        client_ip="127.0.0.1",
        request_id="req-step-up-2",
    )

    assert updated_session.id == session.id
    assert updated_session.last_reauthenticated_at is not None
    # Fresh reauthenticated principal passes recent-auth check.
    fresh_principal = AuthPrincipal(
        user=principal.user, session=updated_session, scope="full"
    )
    service._require_recent_auth(fresh_principal)

    # Replay of same step-up OTP fails.
    with pytest.raises(HTTPException) as replay_exc:
        await service.verify_step_up_otp(
            principal=fresh_principal,
            challenge_id=challenge_id,
            code=code,
            client_ip="127.0.0.1",
            request_id="req-step-up-replay",
        )
    assert replay_exc.value.status_code == 400

    event_types = [e["event_type"] for e in database.store["auth_audit_events"]]
    assert AuthAuditEventType.STEP_UP_REQUESTED.value in event_types
    assert AuthAuditEventType.STEP_UP_SUCCEEDED.value in event_types
    assert AuthAuditEventType.STEP_UP_FAILED.value in event_types


@pytest.mark.asyncio
async def test_step_up_challenge_bound_to_exact_session_and_user() -> None:
    database, user, session, principal, service = _build_step_up_env()
    challenge_id = await service.request_step_up_otp(
        principal=principal,
        channel=OtpChannel.EMAIL,
        client_ip="127.0.0.1",
        request_id="req-bind-1",
    )
    code = _decrypt_code(service, database, challenge_id)

    other_session = session.model_copy(update={"id": ObjectId()})
    database.store["auth_sessions"].append(other_session.to_bson())
    other_session_principal = AuthPrincipal(
        user=user, session=other_session, scope="full"
    )

    # Same user, different session must be rejected.
    with pytest.raises(HTTPException) as session_exc:
        await service.verify_step_up_otp(
            principal=other_session_principal,
            challenge_id=challenge_id,
            code=code,
            client_ip="127.0.0.1",
            request_id="req-bind-wrong-session",
        )
    assert session_exc.value.status_code == 400
    assert database.store["auth_sessions"][0].get("last_reauthenticated_at") is None
    assert database.store["auth_sessions"][1].get("last_reauthenticated_at") is None

    # Different user must also be rejected.
    other_user = user.model_copy(update={"id": ObjectId()})
    other_user_principal = AuthPrincipal(user=other_user, session=session, scope="full")
    with pytest.raises(HTTPException) as user_exc:
        await service.verify_step_up_otp(
            principal=other_user_principal,
            challenge_id=challenge_id,
            code=code,
            client_ip="127.0.0.1",
            request_id="req-bind-wrong-user",
        )
    assert user_exc.value.status_code == 400


@pytest.mark.asyncio
async def test_step_up_enforces_attempt_limits_and_cooldown() -> None:
    database, _user, _session, principal, service = _build_step_up_env()
    challenge_id = await service.request_step_up_otp(
        principal=principal,
        channel=OtpChannel.PHONE,
        client_ip="127.0.0.1",
        request_id="req-su-cooldown-1",
    )

    # Immediate second request hits cooldown.
    with pytest.raises(HTTPException) as cooldown_exc:
        await service.request_step_up_otp(
            principal=principal,
            channel=OtpChannel.PHONE,
            client_ip="127.0.0.1",
            request_id="req-su-cooldown-2",
        )
    assert cooldown_exc.value.status_code == 429

    for attempt in range(service._settings.auth_otp_max_attempts):
        with pytest.raises(HTTPException) as exc:
            await service.verify_step_up_otp(
                principal=principal,
                challenge_id=challenge_id,
                code="000000",
                client_ip="127.0.0.1",
                request_id=f"req-su-attempt-{attempt}",
            )
        assert exc.value.status_code == 400

    assert (
        database.store["auth_otp_active_challenges"][0]["attempt_count"]
        == service._settings.auth_otp_max_attempts
    )


@pytest.mark.asyncio
async def test_refresh_does_not_reset_authentication_age() -> None:
    database, user, session, _principal, service = _build_step_up_env()
    old_auth_time = utc_now() - timedelta(minutes=25)
    refresh_token = service._create_refresh_token(
        user,
        session.id,
        0,
        session.expires_at,
    )
    database.store["auth_sessions"][0]["created_at"] = old_auth_time
    database.store["auth_sessions"][0]["last_reauthenticated_at"] = old_auth_time
    database.store["auth_sessions"][0]["refresh_token_digest"] = (
        service._refresh_digest(refresh_token)
    )

    tokens = await service.refresh(
        refresh_token,
        client_ip="127.0.0.1",
        request_id="req-refresh-age",
    )

    assert tokens.session.created_at == old_auth_time
    assert tokens.session.last_reauthenticated_at == old_auth_time
    refreshed_principal = AuthPrincipal(user=user, session=tokens.session, scope="full")
    with pytest.raises(HTTPException) as exc:
        service._require_recent_auth(refreshed_principal)
    assert exc.value.status_code == 401


def test_require_recent_auth_dependency_allows_fresh_and_rejects_stale() -> None:
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="owner@example.org",
        normalized_email="owner@example.org",
        full_name="Owner User",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    stale_session = AuthSessionDocument(
        id=ObjectId(),
        user_id=user.id,
        refresh_generation=0,
        refresh_token_digest="a" * 64,
        identity_digest="b" * 64,
        created_at=now - timedelta(minutes=30),
        expires_at=now + timedelta(days=1),
        last_used_at=now,
        last_reauthenticated_at=now - timedelta(minutes=20),
    )
    fresh_session = stale_session.model_copy(update={"last_reauthenticated_at": now})

    app = FastAPI()

    @app.post("/sensitive")
    async def sensitive(
        principal: Annotated[AuthPrincipal, Depends(require_recent_auth(15))],
    ) -> dict[str, str]:
        return {"user_id": str(principal.user.id)}

    app.dependency_overrides[get_completed_principal] = lambda: AuthPrincipal(
        user=user, session=stale_session, scope="full"
    )
    client = TestClient(app)
    assert client.post("/sensitive").status_code == 401

    app.dependency_overrides[get_completed_principal] = lambda: AuthPrincipal(
        user=user, session=fresh_session, scope="full"
    )
    assert client.post("/sensitive").status_code == 200


def test_v6_schema_supports_step_up_fields_and_enums() -> None:
    sessions_schema = COLLECTION_VALIDATORS["auth_sessions"]["$jsonSchema"]
    assert isinstance(sessions_schema, dict)
    sessions_props = sessions_schema["properties"]
    assert isinstance(sessions_props, dict)
    assert sessions_props["last_reauthenticated_at"] == {"bsonType": ["date", "null"]}

    for collection_name in (
        "auth_otp_active_challenges",
        "auth_otp_delivery_outbox",
    ):
        schema = COLLECTION_VALIDATORS[collection_name]["$jsonSchema"]
        assert isinstance(schema, dict)
        props = schema["properties"]
        assert isinstance(props, dict)
        assert props["session_id"] == {"bsonType": ["objectId", "null"]}
        purpose_schema = props["purpose"]
        assert isinstance(purpose_schema, dict)
        assert OtpPurpose.STEP_UP_EMAIL.value in purpose_schema["enum"]
        assert OtpPurpose.STEP_UP_PHONE.value in purpose_schema["enum"]

    audit_schema = COLLECTION_VALIDATORS["auth_audit_events"]["$jsonSchema"]
    assert isinstance(audit_schema, dict)
    audit_props = audit_schema["properties"]
    assert isinstance(audit_props, dict)
    event_schema = audit_props["event_type"]
    assert isinstance(event_schema, dict)
    for event_type in (
        AuthAuditEventType.STEP_UP_REQUESTED.value,
        AuthAuditEventType.STEP_UP_SUCCEEDED.value,
        AuthAuditEventType.STEP_UP_FAILED.value,
    ):
        assert event_type in event_schema["enum"]
