"""Opt-in integration tests against a disposable local MongoDB replica set.

Run only when a local loopback replica set is running:
    OPV_RUN_LOCAL_RS_TEST=true
    OPV_LOCAL_RS_URI=mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from bson import ObjectId
from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic import SecretStr
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.errors import OperationFailure

from app.core.config import InvitationWorkerSettings, Settings
from app.db.base import utc_now
from app.db.dependencies import get_database
from app.db.initialization import initialize_database
from app.db.migration_v7 import (
    IDEMPOTENCY_COLLECTION,
    IDEMPOTENCY_INDEX,
    migrate_v7,
)
from app.db.migration_v8 import migrate_v8
from app.db.tenant import OrganizationContext
from app.integrations.otp.providers import MockOtpProvider
from app.main import create_app
from app.modules.auth.authorization import resolve_organization_principal
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.auth.dependencies import get_completed_principal
from app.modules.auth.models import (
    AuthSessionDocument,
    ContactChangePurpose,
    ContactChangeStage,
    OtpChannel,
    OtpPurpose,
)
from app.modules.auth.service import AuthPrincipal, AuthService
from app.modules.auth.sms_guard import SmsDeliveryGuard
from app.modules.memberships.invitation_service import (
    accept_invitation,
    create_invitation,
)
from app.modules.memberships.invitation_worker import InvitationWorker
from app.modules.memberships.invitations_models import InvitationStatus
from app.modules.memberships.models import MembershipDocument, MembershipStatus
from app.modules.notifications.email_templates import decode_email_payload
from app.modules.notifications.models import NotificationChannel, NotificationStatus
from app.modules.notifications.providers import MockNotificationProvider
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.worker import NotificationWorker
from app.modules.organizations.models import OrganizationDocument, OrganizationStatus
from app.modules.organizations.schemas import OrganizationCreate
from app.modules.organizations.service import initialize_organization
from app.modules.roles.models import RoleDocument, RoleName
from app.modules.roles.templates import DEFAULT_ROLE_TEMPLATES
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from scripts import invitation_worker as launcher
from tests.integration.replica_set import disposable_database

RUN_LOCAL_RS = os.getenv("OPV_RUN_LOCAL_RS_TEST") == "true"
LOCAL_RS_URI = os.getenv(
    "OPV_LOCAL_RS_URI",
    "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true",
)

pytestmark = [
    pytest.mark.local_rs,
    pytest.mark.skipif(
        not RUN_LOCAL_RS,
        reason="Set OPV_RUN_LOCAL_RS_TEST=true with a disposable local replica set.",
    ),
]


def _local_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "environment": "testing",
        "auth_enabled": True,
        "auth_jwt_secret": SecretStr("j" * 40),
        "auth_otp_secret": SecretStr("o" * 40),
        "auth_delivery_encryption_key": SecretStr(
            Fernet.generate_key().decode("ascii")
        ),
        "auth_email_provider": "mock",
        "auth_sms_provider": "mock",
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest_asyncio.fixture
async def rs_db() -> AsyncIterator[Any]:
    async with disposable_database(
        f"opv_local_rs_test_{secrets.token_hex(6)}"
    ) as database:
        await initialize_database(database, apply=True)
        await migrate_v7(database)
        await migrate_v7(database)
        await migrate_v8(database)
        yield database


@pytest.mark.asyncio
async def test_v7_to_v8_migration_is_idempotent(rs_db: Any) -> None:
    await migrate_v8(rs_db)
    invitations = await rs_db["organization_invitations"].index_information()
    outbox = await rs_db["organization_invitation_outbox"].index_information()
    assert "organization_invitations_token_uq" in invitations
    assert invitations["organization_invitations_token_uq"]["unique"] is True
    assert outbox["invitation_generation_uq"]["unique"] is True
    assert "organization_invitation_outbox_delivery_uq" in outbox
    assert outbox["organization_invitation_outbox_delivery_uq"]["unique"] is True


@pytest.mark.asyncio
async def test_invitation_create_and_atomic_accept(rs_db: Any) -> None:
    now = utc_now()
    owner = UserDocument(
        id=ObjectId(),
        email="invite-owner@example.org",
        normalized_email="invite-owner@example.org",
        full_name="Invite Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    employee = UserDocument(
        id=ObjectId(),
        email="invitee@example.org",
        normalized_email="invitee@example.org",
        full_name="Invited Employee",
        email_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_many([owner.to_bson(), employee.to_bson()])
    organization = await initialize_organization(
        rs_db,
        principal_user=owner,
        data=OrganizationCreate(name="Invitation Org", slug="invitation-org"),
        idempotency_key="invitation-org-key",
        request_id="invitation-org-request",
    )
    role = await rs_db["roles"].find_one(
        {"organization_id": organization.id, "name": "Viewer"}
    )
    assert role is not None
    token = "a" * 32
    invitation = await create_invitation(
        rs_db,
        organization_id=organization.id,
        actor_user_id=owner.id,
        email=employee.normalized_email,
        role_id=role["_id"],
        encrypted_recipient="encrypted-recipient",
        cipher_message="encrypted-message",
        token=token,
        delivery_id="delivery-" + "a" * 16,
        now=now,
    )
    accepted = await accept_invitation(
        rs_db,
        invitation=invitation,
        token=token,
        user_id=employee.id,
        now=now,
    )
    assert accepted.status is InvitationStatus.ACCEPTED
    membership = await rs_db["memberships"].find_one(
        {"organization_id": organization.id, "user_id": employee.id}
    )
    assert membership is not None
    assert membership["status"] == "active"


@pytest.mark.asyncio
async def test_v6_to_v7_migration_is_idempotent(rs_db: Any) -> None:
    with pytest.raises(ValueError, match="newer"):
        await initialize_database(rs_db, apply=True)
    await migrate_v7(rs_db)
    assert (await rs_db.opv_schema_versions.find_one({"_id": "opv-ai-connect"}))[
        "version"
    ] == 8
    indexes = await rs_db[IDEMPOTENCY_COLLECTION].index_information()
    assert IDEMPOTENCY_INDEX in indexes
    assert indexes[IDEMPOTENCY_INDEX]["unique"] is True
    with pytest.raises(OperationFailure):
        await rs_db[IDEMPOTENCY_COLLECTION].insert_one(
            {
                "_id": ObjectId(),
                "actor_user_id": ObjectId(),
                "idempotency_key": "key",
                "payload_hash": "0" * 64,
                "organization_id": ObjectId(),
                "created_at": utc_now(),
                "unexpected": "rejected",
            }
        )


@pytest.mark.asyncio
async def test_organization_creation_transaction_initializes_roles_and_owner(
    rs_db: Any,
) -> None:
    user = UserDocument(
        id=ObjectId(),
        email="owner@example.org",
        normalized_email="owner@example.org",
        full_name="Organization Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_one(user.to_bson())

    organization = await initialize_organization(
        rs_db,
        principal_user=user,
        data=OrganizationCreate(name="Example Org", slug="example-org"),
        idempotency_key="organization-create-test",
        request_id="test-request",
    )

    roles = [
        document
        async for document in rs_db["roles"].find({"organization_id": organization.id})
    ]
    assert {document["name"] for document in roles} == {
        template.name.value for template in DEFAULT_ROLE_TEMPLATES
    }
    owner = next(document for document in roles if document["name"] == "Owner")
    membership = await rs_db["memberships"].find_one(
        {"organization_id": organization.id, "user_id": user.id}
    )
    assert membership is not None
    assert membership["role_id"] == owner["_id"]
    assert membership["status"] == "active"


@pytest.mark.asyncio
async def test_organization_creation_idempotency_replays_result(rs_db: Any) -> None:
    user = UserDocument(
        id=ObjectId(),
        email="idem@example.org",
        normalized_email="idem@example.org",
        full_name="Idempotent Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_one(user.to_bson())
    data = OrganizationCreate(name="Idempotent Org", slug="idempotent-org")

    first = await initialize_organization(
        rs_db,
        principal_user=user,
        data=data,
        idempotency_key="idem-key",
        request_id="first-request",
    )
    second = await initialize_organization(
        rs_db,
        principal_user=user,
        data=data,
        idempotency_key="idem-key",
        request_id="second-request",
    )

    assert first.id == second.id
    assert await rs_db["organizations"].count_documents({"slug": "idempotent-org"}) == 1


@pytest.mark.asyncio
async def test_organization_creation_transaction_rolls_back_injected_failure(
    rs_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = UserDocument(
        id=ObjectId(),
        email="rollback@example.org",
        normalized_email="rollback@example.org",
        full_name="Rollback Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_one(user.to_bson())
    original_insert = AsyncCollection.insert_one
    calls = 0

    async def fail_second_insert(collection: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        if collection.name == "roles":
            calls += 1
            if calls == 2:
                raise RuntimeError("injected role initialization failure")
        return await original_insert(collection, *args, **kwargs)

    monkeypatch.setattr(AsyncCollection, "insert_one", fail_second_insert)
    with pytest.raises(RuntimeError, match="injected role initialization failure"):
        await initialize_organization(
            rs_db,
            principal_user=user,
            data=OrganizationCreate(name="Rollback Org", slug="rollback-org"),
            idempotency_key="rollback-key",
            request_id="rollback-request",
        )

    assert await rs_db["organizations"].count_documents({"slug": "rollback-org"}) == 0
    assert (
        await rs_db["roles"].count_documents({"organization_id": {"$exists": True}})
        == 0
    )
    assert await rs_db["memberships"].count_documents({"user_id": user.id}) == 0
    assert await rs_db["audit_logs"].count_documents({"actor_user_id": user.id}) == 0
    assert (
        await rs_db[IDEMPOTENCY_COLLECTION].count_documents({"actor_user_id": user.id})
        == 0
    )


@pytest.mark.asyncio
async def test_organization_creation_duplicate_and_conflicting_idempotency(
    rs_db: Any,
) -> None:
    user = UserDocument(
        id=ObjectId(),
        email="idem-conflict@example.org",
        normalized_email="idem-conflict@example.org",
        full_name="Idempotency Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_one(user.to_bson())
    data = OrganizationCreate(name="Idempotency Org", slug="idem-conflict-org")
    first = await initialize_organization(
        rs_db,
        principal_user=user,
        data=data,
        idempotency_key="shared-key",
        request_id="idem-request",
    )
    replay = await initialize_organization(
        rs_db,
        principal_user=user,
        data=data,
        idempotency_key="shared-key",
        request_id="idem-replay",
    )
    assert replay.id == first.id

    with pytest.raises(HTTPException) as conflict:
        await initialize_organization(
            rs_db,
            principal_user=user,
            data=OrganizationCreate(
                name="Different Org", slug="different-conflict-org"
            ),
            idempotency_key="shared-key",
            request_id="idem-conflict",
        )
    assert conflict.value.status_code == 409


@pytest.mark.asyncio
async def test_concurrent_organization_creation_same_key_has_one_result(
    rs_db: Any,
) -> None:
    user = UserDocument(
        id=ObjectId(),
        email="concurrent@example.org",
        normalized_email="concurrent@example.org",
        full_name="Concurrent Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_one(user.to_bson())
    data = OrganizationCreate(name="Concurrent Org", slug="concurrent-org")

    results = await asyncio.gather(
        *[
            initialize_organization(
                rs_db,
                principal_user=user,
                data=data,
                idempotency_key="concurrent-key",
                request_id=f"concurrent-{number}",
            )
            for number in range(2)
        ]
    )
    assert results[0].id == results[1].id
    assert await rs_db["organizations"].count_documents({"slug": "concurrent-org"}) == 1


@pytest.mark.asyncio
async def test_multiple_organizations_under_one_account(rs_db: Any) -> None:
    user = UserDocument(
        id=ObjectId(),
        email="multiple@example.org",
        normalized_email="multiple@example.org",
        full_name="Multiple Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_one(user.to_bson())
    first = await initialize_organization(
        rs_db,
        principal_user=user,
        data=OrganizationCreate(name="First Org", slug="first-org"),
        idempotency_key="first-org-key",
        request_id="multiple-first",
    )
    second = await initialize_organization(
        rs_db,
        principal_user=user,
        data=OrganizationCreate(name="Second Org", slug="second-org"),
        idempotency_key="second-org-key",
        request_id="multiple-second",
    )

    memberships = [
        document async for document in rs_db["memberships"].find({"user_id": user.id})
    ]
    assert {document["organization_id"] for document in memberships} == {
        first.id,
        second.id,
    }


@pytest.mark.asyncio
async def test_organization_api_authorization_and_switching(rs_db: Any) -> None:
    now = utc_now()
    owner = UserDocument(
        id=ObjectId(),
        email="api-owner@example.org",
        normalized_email="api-owner@example.org",
        full_name="API Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    viewer = UserDocument(
        id=ObjectId(),
        email="api-viewer@example.org",
        normalized_email="api-viewer@example.org",
        full_name="API Viewer",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    outsider = UserDocument(
        id=ObjectId(),
        email="api-outsider@example.org",
        normalized_email="api-outsider@example.org",
        full_name="API Outsider",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_many(
        [owner.to_bson(), viewer.to_bson(), outsider.to_bson()]
    )
    organization = await initialize_organization(
        rs_db,
        principal_user=owner,
        data=OrganizationCreate(name="API Org", slug="api-org"),
        idempotency_key="api-org-key",
        request_id="api-org-request",
    )
    viewer_role = await rs_db["roles"].find_one(
        {"organization_id": organization.id, "name": "Viewer"}
    )
    assert viewer_role is not None
    await rs_db["memberships"].insert_one(
        MembershipDocument(
            organization_id=organization.id,
            user_id=viewer.id,
            role_id=viewer_role["_id"],
            status=MembershipStatus.ACTIVE,
            joined_at=now,
        ).to_bson()
    )

    def session_for(user: UserDocument) -> AuthSessionDocument:
        return AuthSessionDocument(
            user_id=user.id,
            refresh_token_digest="0" * 64,
            identity_digest="1" * 64,
            expires_at=now + timedelta(days=1),
        )

    api = create_app(
        Settings(_env_file=None, environment="testing", mongodb_enabled=False)
    )

    async def database_override() -> Any:
        return rs_db

    async def principal_override() -> AuthPrincipal:
        return AuthPrincipal(user=active_user, session=session_for(active_user))

    active_user = owner
    api.dependency_overrides[get_database] = database_override
    api.dependency_overrides[get_completed_principal] = principal_override
    transport = httpx.ASGITransport(app=api)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        active_user = owner
        owner_read = await client.get(f"/api/v1/organizations/{organization.id}")
        assert owner_read.status_code == 200
        owner_update = await client.patch(
            f"/api/v1/organizations/{organization.id}",
            json={"name": "Updated API Org"},
        )
        assert owner_update.status_code == 200

        active_user = viewer
        viewer_update = await client.patch(
            f"/api/v1/organizations/{organization.id}",
            json={"name": "Forbidden Update"},
        )
        assert viewer_update.status_code == 403
        switch = await client.post(f"/api/v1/organizations/{organization.id}/switch")
        assert switch.status_code == 200

        active_user = outsider
        cross_tenant = await client.get(f"/api/v1/organizations/{organization.id}")
        assert cross_tenant.status_code == 403
        invalid = await client.get("/api/v1/organizations/not-an-object-id")
        assert invalid.status_code == 422
        unauthorized = await client.get(f"/api/v1/organizations/{ObjectId()}")
        assert unauthorized.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "onboarding"),
    [
        (UserStatus.SUSPENDED, OnboardingStatus.COMPLETED),
        (UserStatus.ACTIVE, OnboardingStatus.PENDING_ONBOARDING),
    ],
)
async def test_organization_creation_rejects_suspended_or_incomplete_accounts(
    rs_db: Any,
    status: UserStatus,
    onboarding: OnboardingStatus,
) -> None:
    user = UserDocument(
        id=ObjectId(),
        email=f"{status.value}-{onboarding.value}@example.org",
        normalized_email=f"{status.value}-{onboarding.value}@example.org",
        full_name="Restricted Account",
        status=status,
        onboarding_status=onboarding,
    )
    with pytest.raises(HTTPException) as denied:
        await initialize_organization(
            rs_db,
            principal_user=user,
            data=OrganizationCreate(
                name=f"Restricted {status.value}",
                slug=f"restricted-{status.value}",
            ),
            idempotency_key=f"restricted-{status.value}",
            request_id="restricted-request",
        )
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_organization_creation_fails_when_v7_schema_is_unavailable(
    rs_db: Any,
) -> None:
    await rs_db[IDEMPOTENCY_COLLECTION].drop()
    user = UserDocument(
        id=ObjectId(),
        email="missing-schema@example.org",
        normalized_email="missing-schema@example.org",
        full_name="Missing Schema",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    with pytest.raises(HTTPException) as unavailable:
        await initialize_organization(
            rs_db,
            principal_user=user,
            data=OrganizationCreate(
                name="Missing Schema Org", slug="missing-schema-org"
            ),
            idempotency_key="missing-schema-key",
            request_id="missing-schema-request",
        )
    assert unavailable.value.status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "onboarding"),
    [
        (UserStatus.SUSPENDED, OnboardingStatus.COMPLETED),
        (UserStatus.ACTIVE, OnboardingStatus.PENDING_ONBOARDING),
    ],
)
async def test_organization_creation_api_rejects_restricted_accounts(
    rs_db: Any,
    status: UserStatus,
    onboarding: OnboardingStatus,
) -> None:
    user = UserDocument(
        id=ObjectId(),
        email=f"api-{status.value}-{onboarding.value}@example.org",
        normalized_email=f"api-{status.value}-{onboarding.value}@example.org",
        full_name="Restricted API Account",
        status=status,
        onboarding_status=onboarding,
    )
    now = utc_now()
    session = AuthSessionDocument(
        user_id=user.id,
        refresh_token_digest="0" * 64,
        identity_digest="1" * 64,
        expires_at=now + timedelta(days=1),
    )
    principal = AuthPrincipal(user=user, session=session)
    api = create_app(
        Settings(_env_file=None, environment="testing", mongodb_enabled=False)
    )

    async def database_override() -> Any:
        return rs_db

    async def principal_override() -> AuthPrincipal:
        return principal

    api.dependency_overrides[get_database] = database_override
    api.dependency_overrides[get_completed_principal] = principal_override
    transport = httpx.ASGITransport(app=api)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/organizations",
            json={
                "name": "Restricted API Org",
                "slug": f"restricted-api-{status.value}",
            },
            headers={"Idempotency-Key": f"api-{status.value}"},
        )
    assert response.status_code == 403


async def _seed_user_and_session(
    rs_db: Any, service: AuthService
) -> tuple[UserDocument, AuthSessionDocument, AuthPrincipal]:
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="user@example.org",
        normalized_email="user@example.org",
        full_name="Test User",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_one(user.to_bson())
    session = AuthSessionDocument(
        id=ObjectId(),
        user_id=user.id,
        refresh_generation=0,
        refresh_token_digest=service._refresh_digest("initial"),
        identity_digest=service._user_identity_digest(user),
        created_at=now,
        expires_at=now + timedelta(days=1),
        last_used_at=now,
        last_reauthenticated_at=now,
    )
    await rs_db["auth_sessions"].insert_one(session.to_bson())
    return user, session, AuthPrincipal(user=user, session=session, scope="full")


@pytest.mark.asyncio
async def test_rs_transaction_commit_and_rollback(rs_db: Any) -> None:
    async with rs_db.client.start_session() as session:

        async def _abort(txn: Any) -> None:
            await rs_db["notification_outbox"].insert_one(
                {
                    "_id": ObjectId(),
                    "notification_id": "a" * 32,
                    "contact_change_id": "o" * 32,
                    "user_id": ObjectId(),
                    "channel": "email",
                    "encrypted_recipient": "enc",
                    "encrypted_message": "enc",
                    "status": "pending",
                    "attempts": 0,
                    "available_at": utc_now(),
                    "expires_at": utc_now() + timedelta(hours=1),
                    "lease_until": None,
                    "lease_token": None,
                    "created_at": utc_now(),
                    "updated_at": utc_now(),
                },
                session=txn,
            )
            raise RuntimeError("abort")

        with pytest.raises(RuntimeError, match="abort"):
            await session.with_transaction(_abort)

    assert await rs_db["notification_outbox"].count_documents({}) == 0


@pytest.mark.asyncio
async def test_rs_concurrent_otp_verification_single_winner(rs_db: Any) -> None:
    settings = _local_settings()
    service = AuthService(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.rs"),
    )
    _user, _session, principal = await _seed_user_and_session(rs_db, service)
    ch_id = await service.request_step_up_otp(
        principal=principal,
        channel=OtpChannel.EMAIL,
        client_ip="127.0.0.1",
        request_id="req-rs-otp",
    )
    delivery = await rs_db["auth_otp_delivery_outbox"].find_one({"challenge_id": ch_id})
    assert delivery is not None
    code = service._delivery_cipher.decrypt(
        str(delivery["encrypted_code"]),
        kind="otp",
        challenge_id=ch_id,
        channel="email",
        purpose=OtpPurpose.STEP_UP_EMAIL.value,
    )

    results = await asyncio.gather(
        *[
            service.verify_step_up_otp(
                principal=principal,
                challenge_id=ch_id,
                code=code,
                client_ip="127.0.0.1",
                request_id=f"req-rs-verify-{idx}",
            )
            for idx in range(5)
        ],
        return_exceptions=True,
    )
    successes = [r for r in results if isinstance(r, AuthSessionDocument)]
    assert len(successes) == 1


@pytest.mark.asyncio
async def test_rs_contact_replacement_and_notification_atomicity(rs_db: Any) -> None:
    settings = _local_settings()
    service = AuthService(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.rs"),
    )
    user, _session, principal = await _seed_user_and_session(rs_db, service)
    op_id, ch_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="next@example.org",
        client_ip="127.0.0.1",
        request_id="req-rs-cc-1",
    )
    delivery = await rs_db["auth_otp_delivery_outbox"].find_one({"challenge_id": ch_id})
    assert delivery is not None
    existing_code = service._delivery_cipher.decrypt(
        str(delivery["encrypted_code"]),
        kind="otp",
        challenge_id=ch_id,
        channel="email",
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL.value,
    )
    stage, continuation = await service.verify_contact_change_by_challenge(
        principal=principal,
        operation_id=op_id,
        challenge_id=ch_id,
        code=existing_code,
        client_ip="127.0.0.1",
        request_id="req-rs-cc-2",
    )
    assert stage is ContactChangeStage.EXISTING
    assert continuation and len(continuation) == 32

    new_delivery = await rs_db["auth_otp_delivery_outbox"].find_one(
        {"contact_change_id": op_id, "contact_stage": "new"}
    )
    assert new_delivery is not None
    assert continuation == new_delivery["challenge_id"]
    new_code = service._delivery_cipher.decrypt(
        str(new_delivery["encrypted_code"]),
        kind="otp",
        challenge_id=str(new_delivery["challenge_id"]),
        channel="email",
        purpose=OtpPurpose.CONTACT_NEW_EMAIL.value,
    )
    await service.verify_contact_change_by_challenge(
        principal=principal,
        operation_id=op_id,
        challenge_id=str(new_delivery["challenge_id"]),
        code=new_code,
        client_ip="127.0.0.1",
        request_id="req-rs-cc-3",
    )

    updated_user = await rs_db["users"].find_one({"_id": user.id})
    assert updated_user is not None
    assert updated_user["normalized_email"] == "next@example.org"
    assert await rs_db["notification_outbox"].count_documents({}) == 2
    notifications = [
        document
        async for document in rs_db["notification_outbox"].find(
            {"contact_change_id": op_id, "channel": "email"}
        )
    ]
    assert len(notifications) == 2
    decoded_roles = set()
    for notification in notifications:
        stored = service._delivery_cipher.decrypt(
            notification["encrypted_message"],
            kind="identity",
            challenge_id=notification["notification_id"],
            channel="email",
            purpose="security_notification_message",
        )
        decoded = decode_email_payload(
            stored,
            event="contact_change",
            metadata_keys=frozenset({"recipient_role"}),
        )
        assert decoded is not None
        email, metadata = decoded
        assert email.subject == "Your email address was changed"
        assert "next@example.org" not in email.text
        decoded_roles.add(metadata["recipient_role"])
    assert decoded_roles == {"old", "new"}


@pytest.mark.asyncio
async def test_rs_session_refresh_concurrency_revokes_on_reuse(rs_db: Any) -> None:
    settings = _local_settings()
    service = AuthService(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.rs"),
    )
    user, session, _principal = await _seed_user_and_session(rs_db, service)
    refresh_token = service._create_refresh_token(
        user, session.id, 0, session.expires_at
    )
    await rs_db["auth_sessions"].update_one(
        {"_id": session.id},
        {"$set": {"refresh_token_digest": service._refresh_digest(refresh_token)}},
    )

    results = await asyncio.gather(
        service.refresh(refresh_token, client_ip="127.0.0.1", request_id="r1"),
        service.refresh(refresh_token, client_ip="127.0.0.1", request_id="r2"),
        return_exceptions=True,
    )
    failures = [r for r in results if isinstance(r, HTTPException)]
    assert len(failures) >= 1
    doc = await rs_db["auth_sessions"].find_one({"_id": session.id})
    assert doc is not None
    assert doc["revoked_reason"] == "refresh_reuse"
    assert await rs_db.notification_outbox.count_documents({"channel": "email"}) == 1
    provider = MockNotificationProvider()
    assert await _security_worker(service, provider).process_once()
    assert provider.deliveries[0][1] == user.normalized_email
    assert "repeated request" in provider.deliveries[0][2]
    assert refresh_token not in str(provider.deliveries)
    assert (
        await rs_db.notification_outbox.count_documents(
            {"status": "sent", "encrypted_message": "", "encrypted_recipient": ""}
        )
        == 1
    )


@pytest.mark.asyncio
async def test_rs_worker_leases_and_duplicate_suppression(rs_db: Any) -> None:
    repo = NotificationRepository(rs_db)
    nid = "n" * 32
    now = utc_now()
    first = await repo.enqueue_if_absent(
        notification_id=nid,
        contact_change_id="o" * 32,
        user_id=ObjectId(),
        channel=NotificationChannel.EMAIL,
        encrypted_recipient="enc",
        encrypted_message="enc",
        expires_at=now + timedelta(hours=1),
    )
    second = await repo.enqueue_if_absent(
        notification_id=nid,
        contact_change_id="o" * 32,
        user_id=ObjectId(),
        channel=NotificationChannel.EMAIL,
        encrypted_recipient="enc",
        encrypted_message="enc",
        expires_at=now + timedelta(hours=1),
    )
    assert first is True
    assert second is False
    claimed = await repo.claim_next(lease_seconds=60)
    assert claimed is not None
    assert await repo.claim_next(lease_seconds=60) is None
    assert await repo.finish(claimed, status=NotificationStatus.SENT)


@pytest.mark.asyncio
async def test_rs_cross_tenant_authorization(rs_db: Any) -> None:
    settings = _local_settings()
    service = AuthService(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.rs"),
    )
    user, _session, principal = await _seed_user_and_session(rs_db, service)
    now = utc_now()
    org_a = OrganizationDocument(
        id=ObjectId(),
        name="Org A",
        slug="org-a",
        status=OrganizationStatus.ACTIVE,
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    org_b = OrganizationDocument(
        id=ObjectId(),
        name="Org B",
        slug="org-b",
        status=OrganizationStatus.ACTIVE,
        created_by=ObjectId(),
        created_at=now,
        updated_at=now,
    )
    owner_template = next(t for t in DEFAULT_ROLE_TEMPLATES if t.name is RoleName.OWNER)
    role_a = RoleDocument(
        id=ObjectId(),
        organization_id=org_a.id,
        name=owner_template.name.value,
        normalized_name=owner_template.name.value.casefold(),
        permissions=frozenset(owner_template.permissions),
        is_system_role=True,
        created_at=now,
        updated_at=now,
    )
    mem_a = MembershipDocument(
        id=ObjectId(),
        organization_id=org_a.id,
        user_id=user.id,
        role_id=role_a.id,
        status=MembershipStatus.ACTIVE,
        invited_by=user.id,
        joined_at=now,
        created_at=now,
        updated_at=now,
    )
    await rs_db["organizations"].insert_many([org_a.to_bson(), org_b.to_bson()])
    await rs_db["roles"].insert_one(role_a.to_bson())
    await rs_db["memberships"].insert_one(mem_a.to_bson())

    authorized = await resolve_organization_principal(rs_db, principal, org_a.id)
    assert authorized.context == OrganizationContext(
        organization_id=org_a.id, actor_user_id=user.id
    )
    with pytest.raises(HTTPException) as exc:
        await resolve_organization_principal(rs_db, principal, org_b.id)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_rs_sms_quota_concurrency(rs_db: Any) -> None:
    settings = _local_settings(
        auth_sms_global_hourly_max=3,
        auth_sms_global_daily_max=10,
        auth_sms_hourly_destination_max=10,
        auth_sms_hourly_account_max=10,
    )
    guard = SmsDeliveryGuard(rs_db, settings)
    results = await asyncio.gather(
        *[
            guard.consume_quota(phone_number=f"+4479111234{i:02d}", user_id=ObjectId())
            for i in range(8)
        ]
    )
    assert sum(1 for allowed, _ in results if allowed) == 3


@pytest.mark.asyncio
async def test_rs_new_stage_otp_consumption_rolls_back_on_notification_failure(
    rs_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _local_settings()
    service = AuthService(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.rs"),
    )
    user, _session, principal = await _seed_user_and_session(rs_db, service)
    op_id, ex_ch_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="rollback@example.org",
        client_ip="127.0.0.1",
        request_id="req-rs-rb-1",
    )
    ex_delivery = await rs_db["auth_otp_delivery_outbox"].find_one(
        {"challenge_id": ex_ch_id}
    )
    assert ex_delivery is not None
    ex_code = service._delivery_cipher.decrypt(
        str(ex_delivery["encrypted_code"]),
        kind="otp",
        challenge_id=ex_ch_id,
        channel="email",
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL.value,
    )
    await service.verify_contact_change_by_challenge(
        principal=principal,
        operation_id=op_id,
        challenge_id=ex_ch_id,
        code=ex_code,
        client_ip="127.0.0.1",
        request_id="req-rs-rb-2",
    )

    new_delivery = await rs_db["auth_otp_delivery_outbox"].find_one(
        {"contact_change_id": op_id, "contact_stage": "new"}
    )
    assert new_delivery is not None
    new_ch_id = str(new_delivery["challenge_id"])
    new_code = service._delivery_cipher.decrypt(
        str(new_delivery["encrypted_code"]),
        kind="otp",
        challenge_id=new_ch_id,
        channel="email",
        purpose=OtpPurpose.CONTACT_NEW_EMAIL.value,
    )

    async def _fail_enqueue(**kwargs: Any) -> bool:
        del kwargs
        raise RuntimeError("simulated notification_outbox insert failure")

    monkeypatch.setattr(service._notifications, "enqueue_if_absent", _fail_enqueue)

    with pytest.raises(
        RuntimeError, match="simulated notification_outbox insert failure"
    ):
        await service.verify_contact_change_by_challenge(
            principal=principal,
            operation_id=op_id,
            challenge_id=new_ch_id,
            code=new_code,
            client_ip="127.0.0.1",
            request_id="req-rs-rb-3",
        )

    active = await rs_db["auth_otp_active_challenges"].find_one(
        {"challenge_id": new_ch_id}
    )
    cc_new = await rs_db["auth_contact_change_challenges"].find_one(
        {"challenge_id": new_ch_id}
    )
    persisted_user = await rs_db["users"].find_one({"_id": user.id})
    persisted_session = await rs_db["auth_sessions"].find_one({"user_id": user.id})

    assert active is not None and active["consumed_at"] is None
    assert cc_new is not None and cc_new["consumed_at"] is None
    assert cc_new.get("completed_at") is None
    assert persisted_user is not None
    assert persisted_user["normalized_email"] == "user@example.org"
    assert persisted_session is not None and persisted_session["revoked_at"] is None
    assert await rs_db["notification_outbox"].count_documents({}) == 0
    assert (
        await rs_db["auth_audit_events"].count_documents(
            {"event_type": "contact_change_succeeded"}
        )
        == 0
    )


@pytest_asyncio.fixture
async def team(rs_db: Any) -> AsyncIterator[Any]:
    now = utc_now()
    owner = UserDocument(
        id=ObjectId(),
        email="invite-owner@example.org",
        normalized_email="invite-owner@example.org",
        full_name="Invite Owner",
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    employee = UserDocument(
        id=ObjectId(),
        email="invitee@example.org",
        normalized_email="invitee@example.org",
        full_name="Invited Employee",
        email_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await rs_db["users"].insert_many([owner.to_bson(), employee.to_bson()])
    organization = await initialize_organization(
        rs_db,
        principal_user=owner,
        data=OrganizationCreate(name="Invitation Org", slug="invitation-org"),
        idempotency_key="invitation-org-key",
        request_id="invitation-org-request",
    )
    role = await rs_db["roles"].find_one(
        {"organization_id": organization.id, "name": "Viewer"}
    )
    assert role is not None

    settings = _local_settings(
        mongodb_enabled=False, cors_origins=("https://client.example.org",)
    )
    api = create_app(settings)
    acting = [owner]

    async def principal() -> AuthPrincipal:
        return AuthPrincipal(
            user=acting[0],
            session=AuthSessionDocument(
                user_id=acting[0].id,
                refresh_token_digest="0" * 64,
                identity_digest="1" * 64,
                expires_at=now + timedelta(days=1),
            ),
        )

    api.dependency_overrides[get_completed_principal] = principal
    api.dependency_overrides[get_database] = lambda: rs_db
    provider = MockNotificationProvider()
    assert settings.auth_delivery_encryption_key
    cipher = OtpDeliveryCipher(settings.auth_delivery_encryption_key)
    worker = InvitationWorker(
        rs_db,
        cipher,
        provider,
        frontend_origin=settings.cors_origins[0],
        support_email=settings.transactional_support_email,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        url = f"/api/v1/organizations/{organization.id}/invitations"
        body = {"email": employee.email, "role_id": str(role["_id"])}
        result = await client.post(url, json=body)
        assert result.status_code == 200, result.text
        assert "token" not in result.text
        yield (
            client,
            url + "/" + result.json()["id"],
            body,
            acting,
            employee,
            worker,
            provider,
            cipher,
        )


@pytest.mark.asyncio
async def test_invite_races_and_team_access(team: Any, rs_db: Any) -> None:
    client, url, body, acting, user, worker, provider, _ = team
    owner = acting[0]
    root = url.split("/invitations")[0]
    assert (await client.post(root + "/invitations", json=body)).status_code == 409
    assert (await client.post(url + "/resend")).status_code == 429
    assert await worker.process_once()
    payload = {"token": provider.deliveries[0][2].split("&token=")[-1]}
    email = provider.email_payloads[0]
    assert email.subject == "You're invited to join OPV AI Connect"
    assert provider.deliveries[0][2] in email.text
    assert "https://client.example.org/accept-invitation#" in email.html
    assert "<img" not in email.html.lower()
    assert "tracking" not in email.html.lower()

    async def accept() -> int:
        return int((await client.post(url + "/accept", json=payload)).status_code)

    assert await accept() == 403
    acting[0] = user
    await rs_db.users.update_one(
        {"_id": user.id}, {"$set": {"email_verified_at": None}}
    )
    assert await accept() == 403
    await rs_db.users.update_one(
        {"_id": user.id}, {"$set": {"email_verified_at": utc_now()}}
    )
    assert sorted(await asyncio.gather(accept(), accept())) == [200, 409]
    assert await accept() == 409
    members = root + "/members"
    assert (await client.get(members)).status_code == 200
    assert (
        await client.get(f"/api/v1/organizations/{ObjectId()}/members")
    ).status_code == 403
    assert (await client.post(root + "/invitations", json=body)).status_code == 403
    acting[0] = owner
    own = await rs_db.memberships.find_one({"user_id": owner.id})
    target = await rs_db.memberships.find_one({"user_id": user.id})
    path = members + "/" + str(target["_id"])
    for operation in ("suspend", "remove"):
        assert (
            await client.post(members + "/" + str(own["_id"]) + "/" + operation)
        ).status_code == 403
        assert (
            await client.patch(path, json={"role_id": str(own["role_id"])})
        ).status_code == 403
        assert (await client.post(path + "/" + operation)).status_code == 200
        acting[0] = user
        assert (await client.get(members)).status_code == 403
        acting[0] = owner


def _payload(cipher: OtpDeliveryCipher, job: Any) -> dict[str, str]:
    message = cipher.decrypt(
        job["encrypted_message"],
        kind="identity",
        channel="email",
        purpose="organization_invitation_message",
        challenge_id=job["delivery_id"],
    )
    decoded = decode_email_payload(
        message,
        event="organization_invitation",
        metadata_keys=frozenset({"token", "link"}),
    )
    assert decoded is not None
    _, metadata = decoded
    return {"token": metadata["token"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["cancel", "expired", "revoked", "owner", "inactive", "tamper", "expanded"]
)
async def test_invitation_ineligible(team: Any, rs_db: Any, case: str) -> None:
    client, url, _, acting, user, worker, provider, cipher = team
    job = await rs_db.organization_invitation_outbox.find_one({})
    payload = _payload(cipher, job)
    if case == "cancel":
        assert (await client.post(url + "/cancel")).status_code == 200
    elif case == "expired":
        await rs_db.organization_invitations.update_one(
            {}, {"$set": {"expires_at": utc_now() - timedelta(seconds=1)}}
        )
    elif case == "revoked":
        viewer = await rs_db.roles.find_one({"name": "Viewer"})
        await rs_db.memberships.update_one({}, {"$set": {"role_id": viewer["_id"]}})
    elif case == "owner":
        owner = await rs_db.roles.find_one({"name": "Owner"})
        await rs_db.organization_invitations.update_one(
            {}, {"$set": {"role_id": owner["_id"]}}
        )
    elif case == "expanded":
        await rs_db.roles.update_one(
            {"name": "Viewer"}, {"$addToSet": {"permissions": "members.manage"}}
        )
    elif case == "inactive":
        await rs_db.organizations.update_one({}, {"$set": {"status": "suspended"}})
    else:
        await rs_db.organization_invitation_outbox.update_one(
            {}, {"$set": {"encrypted_message": "corrupt"}}
        )
    assert await worker.process_once()
    assert not provider.deliveries
    if case != "tamper":
        acting[0] = user
        assert (await client.post(url + "/accept", json=payload)).status_code in {
            403,
            404,
            409,
            410,
        }
        assert not await rs_db.memberships.find_one({"user_id": user.id})


@pytest.mark.asyncio
@pytest.mark.parametrize("collection", ["audit_logs", "organization_invitation_outbox"])
async def test_resend_rollback_and_generation(
    team: Any, rs_db: Any, collection: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, url, _, acting, user, worker, provider, cipher = team
    invitations = rs_db.organization_invitations
    jobs = rs_db.organization_invitation_outbox
    await invitations.update_one(
        {}, {"$set": {"last_sent_at": utc_now() - timedelta(minutes=2)}}
    )
    before = await invitations.find_one({})
    stale = _payload(cipher, await jobs.find_one({}))
    original = AsyncCollection.insert_one

    async def fail(self: Any, *args: Any, **kwargs: Any) -> Any:
        if self.name == collection:
            raise RuntimeError("forced")
        return await original(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(AsyncCollection, "insert_one", fail)
        assert (await client.post(url + "/resend")).status_code == 500
    assert await invitations.find_one({}) == before
    assert await jobs.count_documents({}) == 1
    results = await asyncio.gather(
        client.post(url + "/resend"), client.post(url + "/resend")
    )
    assert sorted(r.status_code for r in results) in ([200, 409], [200, 429])
    assert await jobs.count_documents({}) == 2
    assert await worker.process_once()
    assert not provider.deliveries
    assert await worker.process_once()
    assert len(provider.deliveries) == 1
    acting[0] = user
    assert (await client.post(url + "/accept", json=stale)).status_code == 403
    current = {"token": provider.deliveries[0][2].split("&token=")[-1]}
    if collection == "audit_logs":
        with monkeypatch.context() as patch:
            patch.setattr(AsyncCollection, "insert_one", fail)
            assert (await client.post(url + "/accept", json=current)).status_code == 500
        assert not await rs_db.memberships.find_one({"user_id": user.id})
    assert (await client.post(url + "/accept", json=current)).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("exhaust", [True, False])
async def test_invitation_worker_leases_and_retry(
    team: Any, rs_db: Any, exhaust: bool, caplog: pytest.LogCaptureFixture
) -> None:
    _, _, _, _, user, worker, provider, cipher = team
    jobs = rs_db.organization_invitation_outbox
    job = await jobs.find_one({})
    token = _payload(cipher, job)["token"]
    assert token not in str(job) and user.email not in str(job)
    provider.failure = True
    assert sorted(
        await asyncio.gather(worker.process_once(), worker.process_once())
    ) == [False, True]
    assert not await worker.process_once()
    provider.failure = exhaust
    for _ in range(4 if exhaust else 1):
        await jobs.update_one({}, {"$set": {"available_at": utc_now()}})
        assert await worker.process_once()
    final = await jobs.find_one({})
    assert final["status"] == ("failed" if exhaust else "sent")
    assert final["attempts"] == (5 if exhaust else 2)
    assert not final["encrypted_message"] and not final["encrypted_recipient"]
    if not exhaust:
        job.update(
            status="processing",
            lease_until=utc_now() - timedelta(seconds=5),
            attempts=2,
        )
        await jobs.replace_one({}, job)
        assert await worker.process_once()
        assert len(provider.deliveries) == 1
    assert not await worker.process_once()
    logs = str(await rs_db.audit_logs.find({}).to_list()) + caplog.text
    assert "invitation_delivery_" in logs
    assert (
        user.email not in logs
        and token not in logs
        and job["encrypted_message"] not in logs
    )


@pytest.mark.asyncio
async def test_invitation_worker_startup(
    rs_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Connection:
        database = rs_db
        closed = False

        async def connect(self) -> bool:
            return True

        async def close(self) -> None:
            self.closed = True

    connection = Connection()
    monkeypatch.setattr(launcher, "MongoDatabase", lambda settings: connection)
    settings = InvitationWorkerSettings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_email_provider="mock",
        auth_sms_provider="mock",
        auth_delivery_encryption_key=SecretStr(Fernet.generate_key().decode()),
        auth_jwt_secret=SecretStr("j" * 40),
        auth_otp_secret=SecretStr("o" * 40),
        mongodb_enabled=True,
        INVITATION_WORKER_MONGODB_URI=SecretStr(LOCAL_RS_URI),
    )
    await launcher.run_worker(
        settings.model_copy(update={"environment": "development"}),
        once=True,
    )
    await launcher.run_worker(settings, once=True)
    assert connection.closed


@pytest.mark.asyncio
async def test_administrator_cannot_change_owner_or_cross_tenants(
    team: Any, rs_db: Any
) -> None:
    client, url, body, acting, user, _, _, _ = team
    owner = acting[0]
    root = url.split("/invitations")[0]
    own = await rs_db.memberships.find_one({"user_id": owner.id})
    admin = await rs_db.roles.find_one({"name": "Administrator"})
    member = MembershipDocument(
        organization_id=own["organization_id"],
        user_id=user.id,
        role_id=admin["_id"],
        status=MembershipStatus.ACTIVE,
    )
    await rs_db.memberships.insert_one(member.to_bson())
    other = await initialize_organization(
        rs_db,
        principal_user=owner,
        data=OrganizationCreate(name="Other Team", slug="other-team"),
        idempotency_key="other-team-key",
        request_id="other-team-request",
    )
    foreign = await rs_db.roles.find_one(
        {"organization_id": other.id, "name": "Viewer"}
    )
    other_url = url.replace(str(own["organization_id"]), str(other.id))
    assert (await client.post(other_url + "/cancel")).status_code == 404
    assert (
        await client.patch(
            root + "/members/" + str(member.id), json={"role_id": str(foreign["_id"])}
        )
    ).status_code == 403
    acting[0] = user
    path = root + "/members/" + str(own["_id"])
    assert (
        await client.patch(path, json={"role_id": body["role_id"]})
    ).status_code == 403
    for action in ("remove", "suspend"):
        assert (await client.post(path + "/" + action)).status_code == 403
    assert (await client.get(root + "/members")).status_code == 200
    acting[0] = owner
    assert (
        await client.patch(
            root + "/members/" + str(member.id), json={"role_id": body["role_id"]}
        )
    ).status_code == 200
    acting[0] = user
    assert (await client.post(url + "/cancel")).status_code == 403
    assert await rs_db.memberships.find_one({"_id": own["_id"]}) == own


@pytest.mark.asyncio
async def test_cancellation_after_claim(
    team: Any, rs_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, url, _, _, _, worker, provider, _ = team
    deliver = worker._deliver

    async def cancel_first(*args: Any) -> str:
        assert await rs_db.organization_invitation_outbox.find_one(
            {"status": "processing"}
        )
        assert (await client.post(url + "/cancel")).status_code == 200
        return str(await deliver(*args))

    monkeypatch.setattr(worker, "_deliver", cancel_first)
    assert await worker.process_once()
    assert not provider.deliveries
    assert await rs_db.organization_invitation_outbox.find_one(
        {"status": "failed", "lease_token": None}
    )


@pytest.mark.asyncio
async def test_worker_audit_failure_and_recovery(
    team: Any, rs_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, _, _, _, worker, provider, _ = team

    async def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("audit unavailable")

    with monkeypatch.context() as patch:
        patch.setattr("app.modules.memberships.invitation_worker.audit", fail)
        with pytest.raises(RuntimeError, match="audit unavailable"):
            await worker.process_once()
    assert len(provider.deliveries) == 1
    jobs = rs_db.organization_invitation_outbox
    assert await jobs.find_one({"status": "processing"})
    assert not await worker.process_once()
    await jobs.update_one(
        {}, {"$set": {"lease_until": utc_now() - timedelta(seconds=1)}}
    )
    assert await worker.process_once()
    assert len(provider.deliveries) == 1
    assert await jobs.find_one({"status": "sent", "attempts": 2})
    assert (
        await rs_db.audit_logs.count_documents(
            {"action": "organization.invitation_delivery_sent"}
        )
        == 1
    )


@pytest.mark.asyncio
async def test_g2_browser_recovery(rs_db: Any) -> None:
    origin = "https://client.example.org"
    settings = _local_settings(mongodb_enabled=False, cors_origins=(origin,))
    api = create_app(settings)
    api.dependency_overrides[get_database] = lambda: rs_db
    service = AuthService(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test"),
    )
    user, _, _ = await _seed_user_and_session(rs_db, service)
    first = await service._create_session(user)
    other = await service._create_session(user)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api),
        base_url="https://api.example.org/api/v1/",
    ) as client:
        client.cookies.set("opv_refresh", first.refresh_token)
        client.cookies.set("opv_csrf", other.csrf_token)
        assert (await client.post("auth/csrf")).status_code == 403
        client.headers["Origin"] = origin
        assert (await client.post("auth/csrf")).status_code == 403
        assert (
            await client.post(
                "auth/refresh", headers={"X-CSRF-Token": other.csrf_token}
            )
        ).status_code == 403
        client.cookies.set("opv_csrf", first.csrf_token)
        response = await client.post("auth/csrf")
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "no-store"
        )
        assert response.json() == {"csrf_token": first.csrf_token}
        assert (await client.post("auth/refresh")).status_code == 403
        rotated = await client.post(
            "auth/refresh", headers={"X-CSRF-Token": first.csrf_token}
        )
        assert (
            rotated.status_code == 200
            and rotated.json()["csrf_token"] != first.csrf_token
        )
        client.cookies.clear()
        client.cookies.set("opv_refresh", first.refresh_token)
        client.cookies.set("opv_csrf", first.csrf_token)
        assert (await client.post("auth/csrf")).status_code == 401


@pytest.mark.asyncio
async def test_g2_organization_conflict_and_rollback(
    team: Any, rs_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.audit.repository import AuditLogRepository

    client, url, *_ = team
    root = url.split("/invitations")[0]
    base = "/api/v1/organizations"
    client.headers["Origin"] = "https://client.example.org"
    headers = {"Idempotency-Key": "repeat"}
    data = {"name": "Second", "slug": "second"}
    first = await client.post(base, headers=headers, json=data)
    replay = await client.post(base, headers=headers, json=data)
    assert first.status_code == replay.status_code == 201
    assert first.json()["id"] == replay.json()["id"]
    assert (await client.get(base + "?limit=1")).json() != (
        await client.get(base + "?limit=1&offset=1")
    ).json()
    response = await client.patch(root, json={"slug": "second"})
    assert response.status_code == 409
    assert response.headers["access-control-allow-origin"] == client.headers["Origin"]

    async def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError

    monkeypatch.setattr(AuditLogRepository, "append", fail)
    failed = await client.patch(root, json={"name": "Changed"})
    assert failed.status_code == 500
    assert failed.headers["access-control-allow-origin"] == client.headers["Origin"]
    assert failed.json()["error"]["request_id"] == failed.headers["x-request-id"]
    assert (await client.get(root)).json()["name"] == "Invitation Org"


@pytest.mark.asyncio
async def test_g2_member_lifecycle(team: Any, rs_db: Any) -> None:
    from urllib.parse import parse_qs

    client, url, body, acting, user, worker, provider, _ = team
    owner = acting[0]
    root = url.split("/invitations")[0]

    async def join(path: str) -> None:
        assert await worker.process_once()
        link = urlsplit(provider.deliveries[-1][2])
        assert link.path == "/accept-invitation" and not link.query
        fields = parse_qs(link.fragment)
        assert fields["organization_id"] == [root.split("/")[-1]]
        assert fields["invitation_id"] == [path.split("/")[-1]]
        acting[0] = user
        response = await client.post(
            path + "/accept", json={"token": fields["token"][0]}
        )
        assert response.status_code == 200 and fields["token"][0] not in response.text
        assert "members.manage" not in (await client.get(root + "/permissions")).json()
        acting[0] = owner

    await join(url)
    assert "members.manage" in (await client.get(root + "/permissions")).json()
    for route in ["/members", "/invitations", "/roles"]:
        assert (await client.get(root + route + "?limit=101")).status_code == 422
    assert len((await client.get(root + "/members?limit=1")).json()) == 1
    member = await rs_db.memberships.find_one({"user_id": user.id})
    path = root + "/members/" + str(member["_id"])
    for action in ("suspend", "reactivate", "remove"):
        result = await client.post(
            path + "/" + action, headers={"X-Request-ID": "spoof"}
        )
        assert result.status_code == 200
        rid = result.headers["x-request-id"]
        assert rid != "spoof" and await rs_db.audit_logs.find_one({"request_id": rid})
        acting[0] = user
        assert (await client.get(root + "/permissions")).status_code == (
            200 if action == "reactivate" else 403
        )
        acting[0] = owner
    assert (await client.post(path + "/reactivate")).status_code == 403
    fresh = await client.post(root + "/invitations", json=body)
    await join(root + "/invitations/" + fresh.json()["id"])
    assert await rs_db.memberships.count_documents({"user_id": user.id}) == 1


@pytest.mark.asyncio
async def test_g2_notification_attempt_budget(rs_db: Any) -> None:
    from unittest.mock import AsyncMock

    repository = NotificationRepository(rs_db)
    cipher = OtpDeliveryCipher(SecretStr(Fernet.generate_key().decode()))
    key = "n" * 32

    def encrypt(kind: str) -> str:
        return cipher.encrypt(
            kind="identity",
            challenge_id=key,
            channel="email",
            purpose="security_notification_" + kind,
            value="synthetic",
        )

    await repository.enqueue(
        notification_id=key,
        contact_change_id="o" * 32,
        user_id=ObjectId(),
        channel=NotificationChannel.EMAIL,
        encrypted_recipient=encrypt("recipient"),
        encrypted_message=encrypt("message"),
        expires_at=utc_now() + timedelta(hours=1),
    )
    provider = AsyncMock()
    provider.send.side_effect = RuntimeError
    changes = AsyncMock()
    changes.is_completed.return_value = True
    worker = NotificationWorker(repository, cipher, provider, changes)
    for count in range(1, 6):
        await rs_db.notification_outbox.update_one(
            {}, {"$set": {"available_at": utc_now()}}
        )
        await asyncio.gather(worker.process_once(), worker.process_once())
        assert provider.send.await_count == count
    assert not await worker.process_once()
    assert await rs_db.notification_outbox.find_one(
        {
            "attempts": 5,
            "status": "failed",
            "encrypted_message": "",
            "encrypted_recipient": "",
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("purpose", "target"),
    [("email", "changed@example.org"), ("mobile", "+447911123457")],
)
async def test_g2_contact_http_continuation(
    rs_db: Any, purpose: str, target: str
) -> None:
    settings = _local_settings(mongodb_enabled=False)
    api = create_app(settings)
    api.dependency_overrides[get_database] = lambda: rs_db
    service = AuthService(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test"),
    )
    user, _, _ = await _seed_user_and_session(rs_db, service)
    tokens = await service._create_session(user)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api),
        base_url="https://api.example.org/api/v1/auth/contact-change/",
        headers={"Authorization": "Bearer " + tokens.access_token},
    ) as client:
        response = await client.post(
            "request", json={"purpose": purpose, "new_identity": target}
        )
        assert response.status_code == 200
        operation = response.json()["operation_id"]
        for stage in ("existing", "new"):
            state = response.json()
            assert state["stage"] == stage and state["operation_id"] == operation
            challenge = state["challenge_id"]
            record = await rs_db.auth_otp_delivery_outbox.find_one(
                {"challenge_id": challenge}
            )
            assert record and record["contact_stage"] == stage
            code = service._delivery_cipher.decrypt(
                record["encrypted_code"],
                kind="otp",
                challenge_id=challenge,
                channel=record["channel"],
                purpose=record["purpose"],
            )
            response = await client.post(
                "verify",
                json={
                    "operation_id": operation,
                    "challenge_id": challenge,
                    "code": code,
                },
            )
            assert response.status_code == 200
        assert response.json() == {"operation_id": operation, "stage": "completed"}
        assert await rs_db.auth_audit_events.find_one(
            {"request_id": response.headers["x-request-id"]}
        )
        assert await rs_db.users.find_one(
            {"_id": user.id, "email" if purpose == "email" else "phone_number": target}
        )
        assert (
            await client.get("https://api.example.org/api/v1/auth/me")
        ).status_code == 401


@pytest.mark.asyncio
async def test_sms_reservation_rollback_and_otp_priority(rs_db: Any) -> None:
    from app.modules.auth.sms_guard import QuotaBlocked

    guard = SmsDeliveryGuard(
        rs_db,
        _local_settings(
            auth_sms_hourly_destination_max=2, auth_sms_global_hourly_max=3
        ),
    )
    first = "+447400123456"
    second = "+447400123457"

    async def notify(number: str) -> bool:
        try:
            await guard.reserve(
                phone_number=number, user_id=ObjectId(), notification=True
            )
        except QuotaBlocked:
            return False
        return True

    assert sum(await asyncio.gather(*(notify(first) for _ in range(6)))) == 1
    assert await notify(second)
    assert not await notify("+447400123458")
    assert await guard.consume_quota(phone_number=first) == (True, None)
    assert await guard.consume_quota(phone_number=second) == (
        False,
        "sms_circuit_breaker_open",
    )
    for scope in ("sms_global_daily", "sms_global_hourly"):
        counter = await rs_db.auth_rate_limits.find_one({"scope": scope})
        assert counter["count"] == 3


@pytest.mark.asyncio
async def test_sms_otp_lease_crash_and_cleanup(rs_db: Any) -> None:
    from app.modules.auth.delivery_outbox import AuthOtpDeliveryOutboxRepository
    from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
    from app.modules.auth.models import OtpDeliveryErrorCode, OtpDeliveryStatus
    from app.modules.auth.sms_guard import StaleReservation

    settings = _local_settings()
    guard = SmsDeliveryGuard(rs_db, settings)
    repository = AuthOtpDeliveryOutboxRepository(rs_db)
    jobs = rs_db.auth_otp_delivery_outbox
    await repository.create_delivery(
        challenge_id="x" * 32,
        generation=1,
        user_id=ObjectId(),
        channel=OtpChannel.PHONE,
        purpose=OtpPurpose.LOGIN_PHONE,
        identity_digest="a" * 64,
        otp_digest="b" * 64,
        encrypted_code="ciphertext",
        request_id="synthetic",
        ip_hash="c" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
    )
    short = await repository.claim_next(lease_seconds=10)
    assert short
    assert await repository.begin_delivery_attempt(short, maximum_attempts=5) is None
    await jobs.update_one(
        {}, {"$set": {"lease_until": utc_now() - timedelta(seconds=1)}}
    )
    assert not await repository.finish(short, status=OtpDeliveryStatus.SENT)
    assert not await repository.retry(
        short,
        available_at=utc_now(),
        error_code=OtpDeliveryErrorCode.PROVIDER_UNAVAILABLE,
    )
    current = await repository.claim_next()
    assert current
    assert not await repository.finish(short, status=OtpDeliveryStatus.SENT)
    attempts = await asyncio.gather(
        *(
            repository.begin_delivery_attempt(current, maximum_attempts=5)
            for _ in range(2)
        )
    )
    assert sum(item is not None for item in attempts) == 1
    attempt = next(item for item in attempts if item)
    with pytest.raises(StaleReservation):
        await guard.reserve(
            phone_number="+447400123456",
            user_id=attempt.user_id,
            authorize=lambda session: repository.authorize_send(short, session=session),
        )
    assert await rs_db.auth_rate_limits.count_documents({}) == 0
    await guard.reserve(
        phone_number="+447400123456",
        user_id=attempt.user_id,
        authorize=lambda session: repository.authorize_send(attempt, session=session),
    )
    assert not await repository.authorize_send(attempt)
    # Simulate a process dying after the durable send fence, before acknowledgement.
    await jobs.update_one(
        {}, {"$set": {"lease_until": utc_now() - timedelta(seconds=1)}}
    )
    sms = MockOtpProvider()
    worker = AuthOtpDeliveryWorker(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=sms,
        logger=logging.getLogger(__name__),
    )
    assert await worker.process_once()
    assert not sms.deliveries
    assert await jobs.find_one(
        {
            "status": "failed",
            "encrypted_code": None,
            "otp_digest": None,
            "lease_token": None,
        }
    )


@pytest.mark.asyncio
async def test_sms_notification_lease_and_ambiguous_recovery(rs_db: Any) -> None:
    from unittest.mock import AsyncMock

    repository = NotificationRepository(rs_db)
    jobs = rs_db.notification_outbox
    await repository.enqueue(
        contact_change_id="x" * 32,
        user_id=ObjectId(),
        channel=NotificationChannel.SMS,
        encrypted_recipient="encrypted",
        encrypted_message="encrypted",
        expires_at=utc_now() + timedelta(hours=1),
    )
    first = await repository.claim_next(lease_seconds=5)
    assert first and not await repository.reserve_attempt(first)
    await jobs.update_one(
        {}, {"$set": {"lease_until": utc_now() - timedelta(seconds=1)}}
    )
    assert not await repository.retry(first, available_at=utc_now())
    assert not await repository.defer(first, available_at=utc_now())
    assert not await repository.finish(first, status=NotificationStatus.SENT)
    current = await repository.claim_next()
    assert current
    assert not await repository.reserve_attempt(first)
    assert (
        sum(
            await asyncio.gather(
                *(repository.reserve_attempt(current) for _ in range(2))
            )
        )
        == 1
    )
    await jobs.update_one(
        {}, {"$set": {"lease_until": utc_now() - timedelta(seconds=1)}}
    )
    provider = MockNotificationProvider()
    worker = NotificationWorker(
        repository,
        OtpDeliveryCipher(SecretStr(Fernet.generate_key().decode())),
        provider,
        AsyncMock(),
        sms_guard=SmsDeliveryGuard(rs_db, _local_settings()),
    )
    assert await worker.process_once()
    assert not provider.deliveries
    assert await jobs.find_one(
        {
            "status": "failed",
            "encrypted_recipient": "",
            "encrypted_message": "",
            "attempts": 1,
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["retry", "lost_lease", "expired", "rejected"])
async def test_resend_otp_outbox(
    rs_db: Any, scenario: str, caplog: pytest.LogCaptureFixture
) -> None:
    import json
    from unittest.mock import patch
    from uuid import uuid4

    from app.core.config import RESEND_ADDRESS, AuthWorkerSettings
    from app.integrations.otp.factory import build_email_provider
    from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
    from app.modules.auth.schemas import LoginEmailOtpRequest

    api = _local_settings(
        auth_email_provider="resend",
        auth_email_from=RESEND_ADDRESS,
        auth_otp_ttl_seconds=187,
    )
    assert build_email_provider(api) is None
    service = AuthService(
        rs_db,
        api,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger(__name__),
    )
    user, _, _ = await _seed_user_and_session(rs_db, service)
    settings = AuthWorkerSettings(
        _env_file=None,
        **api.model_dump(exclude={"mongodb_uri"}),
        resend_allowed_recipients=(user.normalized_email,),
        resend_api_key=SecretStr("re_" + secrets.token_urlsafe(24)),
    )
    worker = AuthOtpDeliveryWorker(
        rs_db,
        settings,
        email_provider=build_email_provider(settings),
        sms_provider=None,
        logger=logging.getLogger(__name__),
    )
    jobs = rs_db.auth_otp_delivery_outbox
    with patch("app.integrations.resend.HTTPSConnection") as https:
        conn = https.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = json.dumps({"id": str(uuid4())}).encode()
        challenge = await service.request_login(
            LoginEmailOtpRequest(email=user.normalized_email),
            client_ip="127.0.0.1",
            request_id="resend-local",
        )
        # Inspect the intermediate encrypted job without making a provider call.
        claimed = await worker._outbox.claim_next()
        assert claimed and await worker._process_claim(claimed)
        https.assert_not_called()
        doc = await jobs.find_one({"challenge_id": challenge})
        assert doc["encrypted_code"] and doc["status"] == "pending_delivery"
        code = service._delivery_cipher.decrypt(
            doc["encrypted_code"],
            kind="otp",
            challenge_id=challenge,
            channel="email",
            purpose="login_email",
        )
        if scenario == "expired":
            await jobs.update_one(
                {}, {"$set": {"expires_at": utc_now() - timedelta(seconds=1)}}
            )
            assert not await worker.process_resend_once(challenge)
            https.assert_not_called()
            return
        if scenario == "lost_lease":
            claimed = await worker._outbox.claim_next()
            assert claimed
            await jobs.update_one({}, {"$set": {"lease_token": "reclaimed"}})
            await worker._deliver(claimed)
            https.assert_not_called()
            assert await jobs.find_one(
                {"status": "processing", "lease_token": "reclaimed"}
            )
            return
        if scenario == "rejected":
            response.status = 401
            assert await worker.process_resend_once(challenge)
            assert await jobs.find_one(
                {
                    "status": "failed",
                    "encrypted_code": None,
                    "last_error_code": "provider_not_configured",
                }
            )
            assert not await worker.process_resend_once(challenge)
            conn.request.assert_called_once()
        else:
            conn.getresponse.side_effect = [
                TimeoutError(code),
                conn.getresponse.return_value,
            ]
            assert await worker.process_resend_once(challenge)
            assert await jobs.find_one(
                {"status": "pending_delivery", "delivery_attempts": 1}
            )
            await jobs.update_one({}, {"$set": {"available_at": utc_now()}})
            assert await worker.process_resend_once(challenge)
            assert conn.request.call_count == 2
            first, second = conn.request.call_args_list
            assert first == second
            message = json.loads(first.kwargs["body"])
            assert code in message["text"]
            assert (
                doc["expires_at"].strftime("%Y-%m-%d %H:%M:%S UTC") in message["text"]
            )
            assert await jobs.find_one(
                {
                    "status": "sent",
                    "delivered_at": None,
                    "encrypted_code": None,
                    "otp_digest": None,
                    "delivery_attempts": 2,
                }
            )
            assert await rs_db.auth_otp_active_challenges.find_one(
                {"challenge_id": challenge, "consumed_at": None, "invalidated_at": None}
            )
        assert settings.resend_api_key
        for value in (
            code,
            challenge,
            user.normalized_email,
            settings.resend_api_key.get_secret_value(),
        ):
            assert value not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario",
    [
        "accepted",
        "timeout",
        "server",
        "rejected",
        "throttled",
        "lease",
        "quota",
        "country",
    ],
)
async def test_twofactor_otp_outbox(
    rs_db: Any, scenario: str, caplog: pytest.LogCaptureFixture
) -> None:
    import json
    from unittest.mock import patch
    from uuid import uuid4

    import phonenumbers

    from app.core.config import AuthWorkerSettings
    from app.integrations.otp.factory import build_sms_provider
    from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
    from app.modules.auth.schemas import LoginPhoneOtpRequest

    api = _local_settings(
        auth_sms_provider="2factor",
        auth_sms_allowed_countries=("IN",),
        auth_sms_hourly_destination_max=1 if scenario == "quota" else 5,
    )
    settings = AuthWorkerSettings(
        _env_file=None,
        **api.model_dump(exclude={"mongodb_uri"}),
        twofactor_template_name="OPV_TEST_ONLY",
        twofactor_test_key=SecretStr("offline_" + secrets.token_urlsafe(24)),
    )
    provider = build_sms_provider(settings)
    assert provider is not None and settings.twofactor_test_key is not None
    service = AuthService(
        rs_db,
        api,
        email_provider=None,
        sms_provider=provider,
        logger=logging.getLogger(__name__),
    )
    user, _, _ = await _seed_user_and_session(rs_db, service)
    example = phonenumbers.example_number_for_type(
        "IN", phonenumbers.PhoneNumberType.MOBILE
    )
    assert example is not None
    phone = phonenumbers.format_number(example, phonenumbers.PhoneNumberFormat.E164)
    if scenario == "country":
        assert user.phone_number
        phone = user.phone_number
    else:
        await rs_db.users.update_one(
            {"_id": user.id}, {"$set": {"phone_number": phone}}
        )
    worker = AuthOtpDeliveryWorker(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=provider,
        logger=logging.getLogger(__name__),
    )
    if scenario == "quota":
        await SmsDeliveryGuard(rs_db, settings).reserve(
            phone_number=phone, user_id=user.id
        )
    jobs = rs_db.auth_otp_delivery_outbox
    with patch("app.integrations.otp.twofactor._OfflineHTTPSConnection") as https:
        conn = https.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = {"server": 503, "throttled": 429}.get(scenario, 200)
        response.read.return_value = json.dumps(
            {
                "Status": "Error"
                if scenario in ("rejected", "throttled")
                else "Success",
                "Details": str(uuid4()),
            }
        ).encode()
        challenge = await service.request_login(
            LoginPhoneOtpRequest(channel="phone", phone_number=phone),
            client_ip="127.0.0.1",
            request_id="local-sms",
        )
        assert await worker.process_once()
        https.assert_not_called()
        doc = await jobs.find_one({"challenge_id": challenge})
        assert doc["status"] == "pending_delivery" and doc["encrypted_code"]
        code = service._delivery_cipher.decrypt(
            doc["encrypted_code"],
            kind="otp",
            challenge_id=challenge,
            channel="phone",
            purpose="login_phone",
        )
        assert doc["otp_digest"] == worker._otp_digest(challenge, user.id, code)
        if scenario == "lease":
            claimed = await worker._outbox.claim_next()
            assert claimed
            await jobs.update_one({}, {"$set": {"lease_token": "reclaimed"}})
            await worker._deliver(claimed)
            https.assert_not_called()
            assert await jobs.find_one(
                {"status": "processing", "lease_token": "reclaimed"}
            )
            assert not await rs_db.auth_rate_limits.find_one(
                {"scope": "sms_global_hourly"}
            )
            return
        if scenario == "timeout":
            conn.getresponse.side_effect = TimeoutError(
                phone, code, settings.twofactor_test_key.get_secret_value()
            )
        assert await worker.process_once()
        if scenario in ("quota", "country"):
            https.assert_not_called()
            assert await jobs.find_one({"status": "suppressed", "encrypted_code": None})
            counter = await rs_db.auth_rate_limits.find_one(
                {"scope": "sms_global_hourly"}
            )
            assert (counter["count"] if counter else 0) == int(scenario == "quota")
            return
        conn.request.assert_called_once()
        path = conn.request.call_args.args[1]
        assert path == "/API/V1/OTP/SEND"
        request = conn.request.call_args.kwargs
        assert json.loads(request["body"]) == {
            "to": phone,
            "template_name": settings.twofactor_template_name,
            "var1": code,
        }
        assert (
            request["headers"]["X-API-Key"]
            == settings.twofactor_test_key.get_secret_value()
        )
        if scenario == "throttled":
            assert await jobs.find_one(
                {"status": "pending_delivery", "delivery_attempts": 1}
            )
            await jobs.update_one({}, {"$set": {"available_at": utc_now()}})
            response.status = 200
            response.read.return_value = json.dumps(
                {"Status": "Success", "Details": str(uuid4())}
            ).encode()
            assert await worker.process_once()
            assert conn.request.call_count == 2
            assert conn.request.call_args.args[1] == path
            assert conn.request.call_args.kwargs == request
        accepted = scenario in ("accepted", "throttled")
        assert await jobs.find_one(
            {
                "status": "sent" if accepted else "failed",
                "encrypted_code": None,
                "otp_digest": None,
                "delivered_at": None,
            }
        )
        assert not await worker.process_once()
        active = await rs_db.auth_otp_active_challenges.find_one(
            {"challenge_id": challenge}
        )
        assert (active["invalidated_at"] is None) == accepted
        assert active["consumed_at"] is None
        for value in (
            phone,
            phone[1:],
            code,
            challenge,
            path,
            settings.twofactor_test_key.get_secret_value(),
        ):
            assert value not in caplog.text


@pytest.mark.asyncio
async def test_resend_claim_is_scoped_before_resolution(rs_db: Any) -> None:
    import json
    from unittest.mock import patch
    from uuid import uuid4

    from app.core.config import RESEND_ADDRESS, AuthWorkerSettings
    from app.integrations.otp.factory import build_email_provider
    from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
    from app.modules.auth.schemas import LoginEmailOtpRequest, LoginPhoneOtpRequest

    api = _local_settings(auth_email_provider="resend", auth_email_from=RESEND_ADDRESS)
    service = AuthService(
        rs_db,
        api,
        email_provider=None,
        sms_provider=MockOtpProvider(),
        logger=logging.getLogger(__name__),
    )
    user, _, principal = await _seed_user_and_session(rs_db, service)
    assert user.phone_number
    settings = AuthWorkerSettings(
        _env_file=None,
        **api.model_dump(exclude={"mongodb_uri"}),
        resend_api_key=SecretStr("re_" + secrets.token_urlsafe(24)),
        resend_allowed_recipients=(user.normalized_email,),
    )
    worker = AuthOtpDeliveryWorker(
        rs_db,
        settings,
        email_provider=build_email_provider(settings),
        sms_provider=None,
        logger=logging.getLogger(__name__),
    )
    meta = {"client_ip": "127.0.0.1", "request_id": "scoped"}
    other = await service.request_login(
        LoginEmailOtpRequest(email="other@example.org"), **meta
    )
    phone = await service.request_login(
        LoginPhoneOtpRequest(channel="phone", phone_number=user.phone_number), **meta
    )
    older = await service.request_step_up_otp(
        principal=principal, channel=OtpChannel.EMAIL, **meta
    )
    jobs = rs_db.auth_otp_delivery_outbox
    unrelated = {"challenge_id": {"$in": [other, phone, older]}}
    before = await jobs.find(unrelated).sort("_id").to_list()
    target = await service.request_login(
        LoginEmailOtpRequest(email=user.normalized_email), **meta
    )
    with patch("app.integrations.resend.HTTPSConnection") as https:
        conn = https.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = json.dumps({"id": str(uuid4())}).encode()
        with pytest.raises(ValueError, match="selected"):
            await worker.process_once()
        assert not await worker.process_resend_once(other)
        assert not await worker.process_resend_once(phone)
        https.assert_not_called()
        assert await worker.process_resend_once(target)
        assert not await worker.process_resend_once(target)
        conn.request.assert_called_once()
        assert await jobs.find_one(
            {"challenge_id": target, "status": "sent", "delivered_at": None}
        )
        assert (
            len(before) == 3
            and await jobs.find(unrelated).sort("_id").to_list() == before
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_name", "outcome"),
    [
        ("2factor_live", "accepted"),
        ("2factor_live", "ambiguous"),
        ("2factor_custom_live", "accepted"),
        ("2factor_custom_live", "ambiguous"),
    ],
)
async def test_twofactor_live_is_one_shot_and_terminal(
    rs_db: Any,
    provider_name: str,
    outcome: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import json
    from unittest.mock import patch

    import phonenumbers

    from app.core.config import AuthWorkerSettings
    from app.integrations.otp.factory import build_sms_provider
    from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
    from app.modules.auth.schemas import LoginPhoneOtpRequest

    example = phonenumbers.example_number_for_type(
        "IN", phonenumbers.PhoneNumberType.MOBILE
    )
    assert example is not None
    phone = phonenumbers.format_number(example, phonenumbers.PhoneNumberFormat.E164)
    api = _local_settings(
        environment=(
            "development" if provider_name == "2factor_custom_live" else "testing"
        ),
        auth_sms_provider=provider_name,
        auth_sms_allowed_countries=("IN",),
    )
    service = AuthService(
        rs_db,
        api,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger(__name__),
    )
    user, _, _ = await _seed_user_and_session(rs_db, service)
    await rs_db.users.update_one({"_id": user.id}, {"$set": {"phone_number": phone}})
    settings = AuthWorkerSettings(
        _env_file=None,
        **api.model_dump(exclude={"mongodb_uri"}),
        twofactor_template_name="OPV_PRORTAL",
        twofactor_api_key=SecretStr("local_test_only_0123456789"),
        twofactor_allowed_numbers=(phone,),
        twofactor_live_enabled=True,
        twofactor_account_compatibility_confirmed=True,
        twofactor_template_approval_confirmed=True,
    )
    provider = build_sms_provider(settings)
    assert provider is not None
    worker = AuthOtpDeliveryWorker(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=provider,
        logger=logging.getLogger(__name__),
    )
    challenge = await service.request_login(
        LoginPhoneOtpRequest(channel="phone", phone_number=phone),
        client_ip="127.0.0.1",
        request_id="local-twofactor-live",
    )
    jobs = rs_db.auth_otp_delivery_outbox
    job = await jobs.find_one({"challenge_id": challenge})
    assert job is not None and job["stage"] == "resolution"
    transport_module = (
        "app.integrations.otp.twofactor_custom_live"
        if provider_name == "2factor_custom_live"
        else "app.integrations.otp.twofactor_live"
    )
    with patch(f"{transport_module}.HTTPSConnection") as https:
        connection = https.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 503 if outcome == "ambiguous" else 200
        response.read.return_value = (
            b'{"Status":"Success","Details":"fixture"}'
            if provider_name == "2factor_custom_live"
            else b'{"status":"sent","session_id":"fixture"}'
        )

        assert not await worker.process_twofactor_once("x" * 32)
        https.assert_not_called()
        assert await worker.process_twofactor_once(challenge)
        assert not await worker.process_twofactor_once(challenge)
        connection.request.assert_called_once()

    expected_status = "sent" if outcome == "accepted" else "failed"
    stored = await jobs.find_one({"challenge_id": challenge})
    assert stored is not None
    assert stored["status"] == expected_status
    assert stored["delivery_attempts"] == 1
    assert stored["encrypted_code"] is None
    assert stored["otp_digest"] is None
    assert stored["delivered_at"] is None
    active = await rs_db.auth_otp_active_challenges.find_one(
        {"challenge_id": challenge}
    )
    assert active is not None
    assert (active["invalidated_at"] is None) == (outcome == "accepted")
    assert await rs_db.auth_rate_limits.find_one({"scope": "sms_global_hourly"})
    if provider_name == "2factor_custom_live":
        method, request_target = connection.request.call_args.args[:2]
        assert method == "GET"
        assert request_target.startswith("/API/V1/local_test_only_0123456789/SMS/%2B91")
        assert request_target.endswith("/OPV_PRORTAL")
        code = request_target.split("/")[-2]
    else:
        body = json.loads(connection.request.call_args.kwargs["body"])
        code = body["var1"]
        assert body == {
            "to": phone,
            "template_name": "OPV_PRORTAL",
            "var1": code,
        }
    assert re.fullmatch(r"[0-9]{6}", code)
    assert active["otp_digest"] == worker._otp_digest(challenge, user.id, code)
    for sensitive in (
        phone[1:],
        code,
        challenge,
        "local_test_only_0123456789",
    ):
        assert sensitive not in caplog.text


@pytest.mark.asyncio
async def test_combined_otp_pilot(rs_db: Any) -> None:
    import json
    from unittest.mock import patch
    from uuid import uuid4

    import phonenumbers

    from app.core.config import RESEND_ADDRESS, AuthWorkerSettings
    from app.integrations.otp.factory import build_email_provider, build_sms_provider
    from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
    from app.modules.auth.schemas import (
        LoginEmailOtpRequest,
        LoginPhoneOtpRequest,
        RegistrationEmailOtpRequest,
    )

    example = phonenumbers.example_number_for_type(
        "IN", phonenumbers.PhoneNumberType.MOBILE
    )
    assert example
    phone = phonenumbers.format_number(example, phonenumbers.PhoneNumberFormat.E164)
    email = "pilot@example.org"
    api = _local_settings(
        auth_email_provider="resend",
        auth_email_from=RESEND_ADDRESS,
        auth_sms_allowed_countries=("IN",),
    )
    common = api.model_dump(
        exclude={"mongodb_uri", "auth_email_provider", "auth_sms_provider"}
    )
    mail = AuthWorkerSettings(
        _env_file=None,
        **common,
        auth_email_provider="resend",
        resend_allowed_recipients=(email,),
        resend_api_key=SecretStr("re_" + secrets.token_urlsafe(24)),
    )
    sms = AuthWorkerSettings(
        _env_file=None,
        **common,
        auth_sms_provider="2factor",
        twofactor_template_name="CONNECT_FIXTURE",
        twofactor_test_key=SecretStr("offline_" + secrets.token_urlsafe(24)),
    )
    logger = logging.getLogger(__name__)
    provider = build_sms_provider(sms)
    service = AuthService(
        rs_db, api, email_provider=None, sms_provider=provider, logger=logger
    )
    email_worker = AuthOtpDeliveryWorker(
        rs_db,
        mail,
        email_provider=build_email_provider(mail),
        sms_provider=None,
        logger=logger,
    )
    sms_worker = AuthOtpDeliveryWorker(
        rs_db, sms, email_provider=None, sms_provider=provider, logger=logger
    )
    from typing import TypedDict

    class Metadata(TypedDict):
        client_ip: str
        request_id: str

    meta: Metadata = {"client_ip": "127.0.0.1", "request_id": "local-pilot"}
    jobs = rs_db.auth_otp_delivery_outbox
    with (
        patch("app.integrations.resend.HTTPSConnection") as https,
        patch("app.integrations.otp.twofactor._OfflineHTTPSConnection") as offline,
    ):
        for transport, payload in [
            (https, {"id": str(uuid4())}),
            (offline, {"Status": "Success", "Details": str(uuid4())}),
        ]:
            response = (
                transport.return_value.getresponse.return_value.__enter__.return_value
            )
            response.status = 200
            response.read.return_value = json.dumps(payload).encode()

        async def deliver(challenge: str, channel: OtpChannel) -> str:
            if channel is OtpChannel.EMAIL:
                assert await email_worker.process_resend_once(challenge)
                message = json.loads(
                    https.return_value.request.call_args.kwargs["body"]
                )
                code = str(message["text"].split("\n\n")[2])
            else:
                if await jobs.find_one(
                    {"challenge_id": challenge, "status": "pending_resolution"}
                ):
                    assert await sms_worker.process_once()
                assert await sms_worker.process_once()
                request = offline.return_value.request.call_args
                assert request.args == ("POST", "/API/V1/OTP/SEND")
                code = str(json.loads(request.kwargs["body"])["var1"])
            assert await jobs.find_one(
                {
                    "challenge_id": challenge,
                    "status": "sent",
                    "delivered_at": None,
                    "encrypted_identity": None,
                    "encrypted_registration": None,
                    "encrypted_code": None,
                    "otp_digest": None,
                    "lease_token": None,
                }
            )
            return code

        registration = RegistrationEmailOtpRequest(
            email=email,
            phone_number=phone,
            country_code="IN",
            first_name="Test",
            last_name="Pilot",
            company_website="https://example.org",
            terms_accepted=True,
        )
        challenge = await service.request_registration_email(registration, **meta)
        code = await deliver(challenge, OtpChannel.EMAIL)
        pending, tokens, _ = await service.verify_otp(
            challenge_id=challenge, code=code, **meta
        )
        assert (
            pending.status is UserStatus.PENDING and pending.phone_verified_at is None
        )
        assert tokens and not tokens.refresh_token
        principal = await service.authenticate_access_token(tokens.access_token)
        assert principal.scope == "registration"
        mobile = await service.request_registration_phone(principal, **meta)
        mobile_code = await deliver(mobile, OtpChannel.PHONE)
        with pytest.raises(HTTPException) as missing:
            await service.verify_otp(challenge_id=mobile, code=mobile_code, **meta)
        assert missing.value.status_code == 401
        active, session, _ = await service.verify_otp(
            challenge_id=mobile, code=mobile_code, principal=principal, **meta
        )
        assert (
            active.status is UserStatus.ACTIVE
            and active.email_verified_at
            and active.phone_verified_at
        )
        assert session and session.refresh_token
        rotated = await service.refresh(session.refresh_token, **meta)
        assert rotated.refresh_token != session.refresh_token
        assert (
            await service.authenticate_access_token(rotated.access_token)
        ).scope == "full"
        cases: list[tuple[LoginEmailOtpRequest | LoginPhoneOtpRequest, OtpChannel]] = [
            (LoginEmailOtpRequest(email=email), OtpChannel.EMAIL),
            (
                LoginPhoneOtpRequest(channel="phone", phone_number=phone),
                OtpChannel.PHONE,
            ),
        ]
        for data, channel in cases:
            login = await service.request_login(data, **meta)
            with pytest.raises(HTTPException) as cooldown:
                await service.request_login(data, **meta)
            assert cooldown.value.status_code == 429
            login_code = await deliver(login, channel)
            _, issued, _ = await service.verify_otp(
                challenge_id=login, code=login_code, **meta
            )
            assert issued and issued.refresh_token
            with pytest.raises(HTTPException) as replay:
                await service.verify_otp(challenge_id=login, code=login_code, **meta)
            assert replay.value.status_code == 400
        assert https.return_value.request.call_count == 2
        assert offline.return_value.request.call_count == 2
        # Use a fresh purpose to expire an issued code without changing the clock.
        principal = await service.authenticate_access_token(rotated.access_token)
        expiring = await service.request_step_up_otp(
            principal=principal, channel=OtpChannel.EMAIL, **meta
        )
        expiring_code = await deliver(expiring, OtpChannel.EMAIL)
        await rs_db.auth_otp_active_challenges.update_one(
            {"challenge_id": expiring},
            {"$set": {"expires_at": utc_now() - timedelta(seconds=1)}},
        )
        with pytest.raises(HTTPException) as expired:
            await service.verify_step_up_otp(
                principal=principal, challenge_id=expiring, code=expiring_code, **meta
            )
        assert expired.value.status_code == 400


def _security_service(db: Any) -> AuthService:
    return AuthService(
        db,
        _local_settings(transactional_support_email="help@example.org"),
        email_provider=None,
        sms_provider=MockOtpProvider(),
        logger=logging.getLogger("test.rs"),
    )


def _security_worker(
    service: AuthService, provider: MockNotificationProvider
) -> NotificationWorker:
    return NotificationWorker(
        service._notifications,
        service._delivery_cipher,
        provider,
        service._contact_changes,
        email_only=True,
    )


@pytest.mark.asyncio
async def test_mobile_change_security_routing_and_recovery(rs_db: Any) -> None:
    service = _security_service(rs_db)
    user, _, principal = await _seed_user_and_session(rs_db, service)
    meta: dict[str, Any] = {"client_ip": "127.0.0.1", "request_id": "mobile-security"}
    target = "+447911123457"
    operation, challenge = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.MOBILE,
        new_identity=target,
        **meta,
    )
    for purpose in (OtpPurpose.CONTACT_EXISTING_MOBILE, OtpPurpose.CONTACT_NEW_MOBILE):
        assert await rs_db.notification_outbox.count_documents({}) == 0
        job = await rs_db.auth_otp_delivery_outbox.find_one({"challenge_id": challenge})
        code = service._delivery_cipher.decrypt(
            job["encrypted_code"],
            kind="otp",
            challenge_id=challenge,
            channel="phone",
            purpose=purpose.value,
        )
        stage, continuation = await service.verify_contact_change_by_challenge(
            principal=principal,
            operation_id=operation,
            challenge_id=challenge,
            code=code,
            **meta,
        )
        if stage is ContactChangeStage.EXISTING:
            assert continuation
            challenge = continuation
    jobs = await rs_db.notification_outbox.find(
        {"contact_change_id": operation}
    ).to_list()
    assert len(jobs) == 3
    routes = set()
    for job in jobs:
        recipient = service._delivery_cipher.decrypt(
            job["encrypted_recipient"],
            kind="identity",
            challenge_id=job["notification_id"],
            channel=job["channel"],
            purpose="security_notification_recipient",
        )
        routes.add((job["channel"], recipient))
    assert routes == {
        ("sms", user.phone_number),
        ("sms", target),
        ("email", user.normalized_email),
    }
    provider = MockNotificationProvider()
    worker = _security_worker(service, provider)
    assert await worker.process_once()
    assert not await worker.process_once()
    assert len(provider.deliveries) == 1
    email = provider.email_payloads[0]
    assert "mobile number" in email.subject
    assert all(
        x not in email.text + email.html
        for x in (
            user.normalized_email,
            str(user.phone_number),
            target,
            challenge,
            operation,
        )
    )
    recovered = await service.recover_contact_change(
        user_id=user.id,
        operation_id=operation,
        purpose=ContactChangePurpose.MOBILE,
        old_identity=str(user.phone_number),
        target_identity=target,
        **meta,
    )
    assert recovered["notifications_created"] == 0
    assert await rs_db.notification_outbox.count_documents({}) == 3


@pytest.mark.asyncio
async def test_session_notice_ownership_once_and_retry(rs_db: Any) -> None:
    service = _security_service(rs_db)
    user, target, _ = await _seed_user_and_session(rs_db, service)
    meta: dict[str, Any] = {"request_id": "session-security", "client_ip": "127.0.0.1"}
    assert not await service.revoke_session_for_user(
        target.id, user_id=ObjectId(), **meta
    )
    assert await rs_db.notification_outbox.count_documents({}) == 0
    results = await asyncio.gather(
        *(
            service.revoke_session_for_user(target.id, user_id=user.id, **meta)
            for _ in range(2)
        )
    )
    assert sum(results) == 1
    jobs = rs_db.notification_outbox
    assert await jobs.count_documents({}) == 1
    job = await jobs.find_one({})
    assert user.normalized_email not in str(job)
    assert str(target.id) not in str(job)
    provider = MockNotificationProvider()
    worker = _security_worker(service, provider)
    provider.failure = True
    assert await worker.process_once()
    retry = await jobs.find_one({})
    assert retry["status"] == "pending" and retry["attempts"] == 1
    assert retry["encrypted_message"] == job["encrypted_message"]
    assert not provider.deliveries
    await jobs.update_one({}, {"$set": {"available_at": utc_now()}})
    provider.failure = False
    assert await worker.process_once()
    assert not await worker.process_once()
    assert len(provider.deliveries) == 1
    channel, recipient, message = provider.deliveries[0]
    assert (channel, recipient) == ("email", user.normalized_email)
    assert "session" in message and user.normalized_email not in message
    assert str(target.id) not in message and str(user.id) not in message
    assert (
        await jobs.count_documents(
            {
                "status": "sent",
                "attempts": 2,
                "encrypted_message": "",
                "encrypted_recipient": "",
                "lease_token": None,
            }
        )
        == 1
    )


@pytest.mark.asyncio
async def test_logout_all_single_notice_normal_logout_silent(rs_db: Any) -> None:
    service = _security_service(rs_db)
    user, target, _ = await _seed_user_and_session(rs_db, service)
    meta: dict[str, Any] = {"request_id": "logout-security", "client_ip": "127.0.0.1"}
    await service.revoke_session(target.id, user_id=user.id, **meta)
    assert await rs_db.notification_outbox.count_documents({}) == 0
    await service._create_session(user)
    await service._create_session(user)
    assert await rs_db.notification_outbox.count_documents({}) == 0
    assert await service.revoke_all_sessions(user.id, **meta) == 2
    assert await service.revoke_all_sessions(user.id, **meta) == 0
    assert await rs_db.notification_outbox.count_documents({}) == 1
    provider = MockNotificationProvider()
    assert await _security_worker(service, provider).process_once()
    assert provider.email_payloads[0].subject == "Your sessions were signed out"


@pytest.mark.asyncio
async def test_session_notice_atomicity_and_recipient_binding(
    rs_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import AsyncMock

    service = _security_service(rs_db)
    user, target, _ = await _seed_user_and_session(rs_db, service)
    meta: dict[str, Any] = {"request_id": "atomic-security", "client_ip": "127.0.0.1"}
    with monkeypatch.context() as scoped:
        scoped.setattr(
            service._notifications,
            "enqueue_if_absent",
            AsyncMock(side_effect=RuntimeError("insert failure")),
        )
        with pytest.raises(RuntimeError, match="insert failure"):
            await service.revoke_session_for_user(target.id, user_id=user.id, **meta)
    assert await rs_db.auth_sessions.count_documents({"revoked_at": None}) == 1
    assert (
        await rs_db.auth_audit_events.count_documents({"event_type": "session_revoked"})
        == 0
    )
    assert await rs_db.notification_outbox.count_documents({}) == 0
    assert await service.revoke_session_for_user(target.id, user_id=user.id, **meta)
    await rs_db.notification_outbox.update_one({}, {"$set": {"user_id": ObjectId()}})
    provider = MockNotificationProvider()
    assert await _security_worker(service, provider).process_once()
    assert not provider.deliveries
    assert (
        await rs_db.notification_outbox.count_documents(
            {"status": "failed", "encrypted_message": "", "encrypted_recipient": ""}
        )
        == 1
    )


@pytest.mark.asyncio
async def test_unverified_email_cannot_receive_session_notice(rs_db: Any) -> None:
    service = _security_service(rs_db)
    user, target, _ = await _seed_user_and_session(rs_db, service)
    await rs_db.users.update_one(
        {"_id": user.id}, {"$set": {"email_verified_at": None}}
    )
    assert await service.revoke_session_for_user(
        target.id, user_id=user.id, request_id="unverified", client_ip="127.0.0.1"
    )
    assert await rs_db.notification_outbox.count_documents({}) == 0


@pytest.mark.asyncio
async def test_session_provider_retry_budget_clears_payload(rs_db: Any) -> None:
    from app.modules.notifications.repository import MAX_DELIVERY_ATTEMPTS

    service = _security_service(rs_db)
    user, target, _ = await _seed_user_and_session(rs_db, service)
    assert await service.revoke_session_for_user(
        target.id, user_id=user.id, request_id="bounded", client_ip="127.0.0.1"
    )
    provider = MockNotificationProvider()
    provider.failure = True
    worker = _security_worker(service, provider)
    jobs = rs_db.notification_outbox
    for _ in range(MAX_DELIVERY_ATTEMPTS):
        await jobs.update_one({}, {"$set": {"available_at": utc_now()}})
        assert await worker.process_once()
    assert not await worker.process_once()
    assert not provider.deliveries
    assert (
        await jobs.count_documents(
            {
                "status": "failed",
                "attempts": MAX_DELIVERY_ATTEMPTS,
                "encrypted_recipient": "",
                "encrypted_message": "",
                "lease_token": None,
            }
        )
        == 1
    )
