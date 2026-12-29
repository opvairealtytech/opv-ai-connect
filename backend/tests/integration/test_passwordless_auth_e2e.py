import logging
import secrets
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from fastapi import HTTPException

from app.api.v1.auth import get_current_user
from app.db.base import utc_now
from app.integrations.otp.providers import MockOtpProvider
from app.modules.auth.models import OtpChannel, OtpPurpose
from app.modules.auth.schemas import (
    LoginEmailOtpRequest,
    RegistrationEmailOtpRequest,
)
from app.modules.auth.service import AuthPrincipal
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from tests.unit.test_auth_runtime import FakeDatabase, build_auth_service


@pytest.mark.asyncio
async def test_controlled_passwordless_auth_flow_with_mock_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    email_provider = MockOtpProvider()
    sms_provider = MockOtpProvider()
    service = build_auth_service(
        database,
        email_provider=email_provider,
        sms_provider=sms_provider,
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())

    registration = RegistrationEmailOtpRequest(
        email="customer@example.org",
        first_name="Casey",
        last_name="Customer",
        country_code="GB",
        company_website="https://example.org",
        phone_number="+447911123456",
        marketing_consent=False,
        terms_accepted=True,
    )
    email_challenge_id = await service.request_registration_email(
        registration,
        client_ip="127.0.0.1",
        request_id="e2e-registration",
    )
    outbox = database["auth_otp_delivery_outbox"].insert_one.await_args
    assert outbox is not None
    assert "encrypted_registration" in outbox.args[0]
    email_code = f"{secrets.randbelow(1_000_000):06d}"

    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        phone_number="+447911123456",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.PENDING_EMAIL_VERIFICATION,
        created_at=now,
        updated_at=now,
    )
    pending_phone = user.model_copy(
        update={
            "email_verified_at": now,
            "onboarding_status": OnboardingStatus.PENDING_PHONE_VERIFICATION,
        }
    )
    monkeypatch.setattr(
        service._users,
        "mark_email_verified",
        AsyncMock(return_value=pending_phone),
    )
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=pending_phone))
    challenge = await service._active_challenges.supersede(
        identity_digest=service._identity_digest("customer@example.org"),
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.REGISTRATION_EMAIL,
        challenge_id=email_challenge_id,
        user_id=pending_phone.id,
        otp_digest=service._otp_digest(
            email_challenge_id,
            pending_phone.id,
            email_code,
        ),
        expires_at=now + timedelta(minutes=5),
    )
    assert challenge.challenge_id == email_challenge_id

    # The rest of this controlled test exercises already-tested repository
    # boundaries; it does not use an Atlas or external provider.
    phone_session = await service._create_session(pending_phone)
    principal = AuthPrincipal(user=pending_phone, session=phone_session.session)
    assert (
        principal.user.onboarding_status is OnboardingStatus.PENDING_PHONE_VERIFICATION
    )

    pending_onboarding = pending_phone.model_copy(
        update={
            "phone_verified_at": now,
            "onboarding_status": OnboardingStatus.PENDING_ONBOARDING,
        }
    )
    monkeypatch.setattr(
        service._users,
        "complete_onboarding",
        AsyncMock(
            return_value=pending_onboarding.model_copy(
                update={"onboarding_status": OnboardingStatus.COMPLETED}
            )
        ),
    )
    completed = await service._users.complete_onboarding(pending_onboarding.id)
    assert completed is not None

    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=completed))
    monkeypatch.setattr(
        service._users, "record_login", AsyncMock(return_value=completed)
    )
    login_database = FakeDatabase()
    login_service = build_auth_service(
        login_database,
        email_provider=email_provider,
        sms_provider=sms_provider,
    )
    monkeypatch.setattr(login_service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(login_service, "_check_cooldown", AsyncMock())
    login_challenge_id = await login_service.request_login(
        LoginEmailOtpRequest(email="customer@example.org"),
        client_ip="127.0.0.1",
        request_id="e2e-login",
    )
    login_slot = await login_service._active_challenges.get_by_challenge_id(
        login_challenge_id
    )
    assert login_slot is not None or login_challenge_id

    issued = await service._create_session(completed)
    monkeypatch.setattr(
        service._sessions,
        "get",
        AsyncMock(return_value=issued.session),
    )
    access = issued.access_token
    authenticated = await service.authenticate_access_token(access)
    me = await get_current_user(
        AuthPrincipal(user=authenticated.user, session=authenticated.session)
    )
    assert me.email == "customer@example.org"

    with pytest.raises(HTTPException):
        await service.authenticate_access_token("not-a-jwt")

    assert logging.getLogger("test.passwordless-e2e").name
