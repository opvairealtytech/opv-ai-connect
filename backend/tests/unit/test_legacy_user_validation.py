"""Synthetic only. No restored identifiers, messages or live database."""

import logging
from datetime import timedelta
from typing import cast
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from bson import ObjectId
from pydantic import ValidationError

from app.core.config import Settings
from app.db.base import utc_now
from app.db.dependencies import get_database
from app.db.repository import Database
from app.integrations.otp.providers import MockOtpProvider
from app.main import create_app
from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
from app.modules.auth.dependencies import get_auth_service
from app.modules.auth.models import (
    ActiveOtpChallengeDocument,
    AuthOtpDeliveryDocument,
    OtpChannel,
    OtpDeliveryStage,
    OtpDeliveryStatus,
    OtpPurpose,
)
from app.modules.auth.schemas import CurrentUserResponse, RegistrationEmailOtpRequest
from app.modules.users.models import UserDocument
from app.modules.users.repository import InvalidStoredIdentity
from tests.unit.test_auth_runtime import FakeDatabase, build_auth_service


def malformed() -> dict[str, object]:
    return {
        "_id": ObjectId(),
        "email": "<fixture>@[invalid].{bad}",
        "normalized_email": "<fixture>@[invalid].{bad}",
        "phone_number": "+" + "1" + "200" + "555" + "0000",
        "full_name": "synthetic-marker",
        "status": "active",
        "onboarding_status": "pending_email_verification",
        "deleted_at": None,
    }


def test_contact_rules_reject_legacy_user_and_response() -> None:
    raw = malformed()
    with pytest.raises(ValidationError) as exc:
        UserDocument.model_validate(raw)
    assert {e["loc"][0] for e in exc.value.errors(include_input=False)} == {
        "email",
        "normalized_email",
        "phone_number",
    }
    with pytest.raises(ValidationError) as exc:
        CurrentUserResponse.model_validate(
            {
                "id": str(raw["_id"]),
                **{
                    k: raw[k]
                    for k in ("email", "phone_number", "full_name", "onboarding_status")
                },
            }
        )
    assert {e["loc"][0] for e in exc.value.errors(include_input=False)} == {
        "email",
        "phone_number",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["login", "register"])
async def test_legacy_user_api(flow: str, monkeypatch: pytest.MonkeyPatch) -> None:
    db = FakeDatabase()
    raw = malformed()
    db["users"].find_one.return_value = raw
    service = build_auth_service(db)
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    challenge = ActiveOtpChallengeDocument(
        identity_digest="a" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL
        if flow == "login"
        else OtpPurpose.REGISTRATION_EMAIL,
        generation=1,
        challenge_id="x" * 32,
        user_id=cast(ObjectId, raw["_id"]),
        expires_at=utc_now() + timedelta(minutes=2),
    )
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    api = create_app(
        Settings(_env_file=None, environment="testing", mongodb_enabled=False)
    )
    api.dependency_overrides[get_auth_service] = lambda: service
    api.dependency_overrides[get_database] = lambda: db
    log = Mock(spec=logging.Logger)
    monkeypatch.setattr(api.state, "logger", log)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api), base_url="https://test"
    ) as client:
        base = "/api/v1/auth/" + flow
        payload = {"email": raw["email"], "channel": "email"}
        if flow == "register":
            payload.update(
                first_name="Case",
                last_name="Fixture",
                company_website="https://example.org",
                country_code="US",
                phone_number=raw["phone_number"],
                terms_accepted=True,
            )
        invalid = await client.post(base + "/request-otp", json=payload)
        assert invalid.status_code == 422
        if flow == "login":
            phone = await client.post(
                base + "/request-otp",
                json={"phone_number": raw["phone_number"], "channel": "phone"},
            )
            assert phone.status_code == 422
            assert str(raw["phone_number"]) not in phone.text
        db["users"].find_one.assert_not_awaited()
        for path in ("/api/v1/auth/me", "/api/v1/organizations"):
            assert (await client.get(path)).status_code == 401
        response = await client.post(
            base + "/verify-otp",
            json={"challenge_id": challenge.challenge_id, "code": "000000"},
        )
        db["users"].find_one.assert_awaited_once()
        db["auth_sessions"].insert_one.assert_not_awaited()
        assert not response.cookies and set(response.json()) == {"error"}
        for key in ("_id", "email", "phone_number", "full_name"):
            assert str(raw[key]) not in invalid.text + response.text + str(
                log.mock_calls
            )
        assert response.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "purpose", [OtpPurpose.LOGIN_EMAIL, OtpPurpose.REGISTRATION_EMAIL]
)
async def test_malformed_lookup_worker(
    monkeypatch: pytest.MonkeyPatch, purpose: OtpPurpose
) -> None:
    # A valid lookup email with an invalid companion field can reach resolution.
    db = FakeDatabase()
    provider = MockOtpProvider()
    service = build_auth_service(db, email_provider=provider)
    worker = AuthOtpDeliveryWorker(
        cast(Database, db),
        service._settings,
        email_provider=provider,
        sms_provider=None,
        logger=logging.getLogger("test.legacy"),
    )
    identity = "fixture@example.org"
    db["users"].find_one.return_value = {
        **malformed(),
        "email": identity,
        "normalized_email": identity,
    }
    now = utc_now()
    cid = "x" * 32
    delivery = AuthOtpDeliveryDocument(
        generation=1,
        challenge_id=cid,
        channel=OtpChannel.EMAIL,
        purpose=purpose,
        identity_digest=worker._identity_digest(identity),
        encrypted_identity=worker._cipher.encrypt(
            kind="identity",
            challenge_id=cid,
            channel="email",
            purpose=purpose.value,
            value=identity,
        ),
        request_id="test-only",
        ip_hash="b" * 64,
        stage=OtpDeliveryStage.RESOLUTION,
        status=OtpDeliveryStatus.PROCESSING,
        available_at=now,
        expires_at=now + timedelta(minutes=2),
        created_at=now,
        updated_at=now,
    )
    if purpose is OtpPurpose.REGISTRATION_EMAIL:
        signup = RegistrationEmailOtpRequest(
            email=identity,
            first_name="Test",
            last_name="Fixture",
            country_code="GB",
            company_website="https://example.org",
            phone_number="+447911123456",
            terms_accepted=True,
        )
        delivery.encrypted_registration = worker._cipher.encrypt(
            kind="registration",
            challenge_id=cid,
            channel="email",
            purpose=purpose.value,
            value=signup.model_dump_json(),
        )
    monkeypatch.setattr(worker._outbox, "claim_next", AsyncMock(return_value=delivery))
    monkeypatch.setattr(worker, "_is_current_generation", AsyncMock(return_value=True))
    finish = AsyncMock(return_value=True)
    monkeypatch.setattr(worker._outbox, "finish", finish)
    assert await worker.process_once()
    assert not provider.deliveries
    db["users"].find_one.assert_awaited_once()
    db["users"].insert_one.assert_not_awaited()
    finish.assert_awaited_once_with(delivery, status=OtpDeliveryStatus.SUPPRESSED)


@pytest.mark.asyncio
async def test_malformed_account_denied_before_response_or_tenant_lookup() -> None:
    db = FakeDatabase()
    service = build_auth_service(db)
    user = UserDocument(
        email="fixture@example.org",
        normalized_email="fixture@example.org",
        full_name="Test Fixture",
        email_verified_at=utc_now(),
        phone_verified_at=utc_now(),
        status="active",
        onboarding_status="completed",
    )
    issued = await service._create_session(user)
    db["auth_sessions"].find_one.return_value = issued.session.to_bson()
    db["users"].find_one.return_value = {**malformed(), "_id": user.id}
    api = create_app(
        Settings(_env_file=None, environment="testing", mongodb_enabled=False)
    )
    api.dependency_overrides[get_auth_service] = lambda: service
    api.dependency_overrides[get_database] = lambda: db
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api), base_url="https://test"
    ) as client:
        for endpoint in (
            "auth/me",
            "organizations",
            f"organizations/{ObjectId()}/members",
        ):
            response = await client.get(
                "/api/v1/" + endpoint,
                headers={"Authorization": "Bearer " + issued.access_token},
            )
            assert response.status_code == 401
            assert not response.cookies and set(response.json()) == {"error"}
            assert "synthetic-marker" not in response.text
    assert db["users"].find_one.await_count == 3
    db["memberships"].find_one.assert_not_awaited()
    db["auth_sessions"].update_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_stored_phone_owner_is_not_available() -> None:
    db = FakeDatabase()
    service = build_auth_service(db)
    phone = "+447911123456"
    db["users"].find_one.return_value = {**malformed(), "phone_number": phone}
    with pytest.raises(InvalidStoredIdentity) as exc:
        await service._users.get_by_phone(phone)
    assert not str(exc.value)
    assert exc.value.__suppress_context__
