"""Phase E1 tests for multi-tenant authentication context and RBAC enforcement."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Any, cast

import pytest
from bson import ObjectId
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.db.base import utc_now
from app.db.dependencies import get_database
from app.modules.auth.authorization import (
    AuthorizedOrganizationPrincipal,
    assert_can_assign_role,
    assert_can_grant_permissions,
    require_permission,
    resolve_organization_principal,
)
from app.modules.auth.dependencies import get_completed_principal
from app.modules.auth.models import AuthSessionDocument
from app.modules.auth.service import AuthPrincipal
from app.modules.memberships.models import MembershipDocument, MembershipStatus
from app.modules.organizations.models import OrganizationDocument, OrganizationStatus
from app.modules.roles.models import PermissionId, RoleDocument, RoleName
from app.modules.roles.templates import DEFAULT_ROLE_TEMPLATES
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from tests.unit.test_contact_change_atomicity import InMemoryDatabase

ALL_PERMISSIONS: tuple[PermissionId, ...] = (
    "organization.read",
    "organization.update",
    "organization.delete",
    "members.read",
    "members.invite",
    "members.manage",
    "roles.read",
    "roles.manage",
    "audit_logs.read",
    "knowledge.read",
    "knowledge.manage",
)

TEMPLATE_BY_NAME = {template.name: template for template in DEFAULT_ROLE_TEMPLATES}


def _make_principal(
    *,
    status: UserStatus = UserStatus.ACTIVE,
    onboarding: OnboardingStatus = OnboardingStatus.COMPLETED,
    deleted: bool = False,
    scope: str = "full",
) -> AuthPrincipal:
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="member@example.org",
        normalized_email="member@example.org",
        full_name="Member User",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=status,
        onboarding_status=onboarding,
        deleted_at=now if deleted else None,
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
    return AuthPrincipal(
        user=user,
        session=session,
        scope=cast(Any, scope),
    )


def _seed_tenant(
    database: InMemoryDatabase,
    *,
    actor_user_id: ObjectId,
    role_name: RoleName = RoleName.OWNER,
    org_status: OrganizationStatus = OrganizationStatus.ACTIVE,
    org_deleted: bool = False,
    membership_status: MembershipStatus = MembershipStatus.ACTIVE,
    role_org_override: ObjectId | None = None,
    slug: str = "acme-realty",
) -> tuple[OrganizationDocument, RoleDocument, MembershipDocument]:
    now = utc_now()
    org = OrganizationDocument(
        id=ObjectId(),
        name="Acme Realty",
        slug=slug,
        status=org_status,
        created_by=actor_user_id,
        created_at=now,
        updated_at=now,
        deleted_at=now if org_deleted else None,
    )
    template = TEMPLATE_BY_NAME[role_name]
    role = RoleDocument(
        id=ObjectId(),
        organization_id=role_org_override or org.id,
        name=template.name.value,
        normalized_name=template.name.value.casefold(),
        description=template.description,
        permissions=frozenset(template.permissions),
        is_system_role=True,
        created_at=now,
        updated_at=now,
    )
    membership = MembershipDocument(
        id=ObjectId(),
        organization_id=org.id,
        user_id=actor_user_id,
        role_id=role.id,
        status=membership_status,
        invited_by=actor_user_id,
        joined_at=now if membership_status is MembershipStatus.ACTIVE else None,
        created_at=now,
        updated_at=now,
    )
    database.store.setdefault("organizations", []).append(org.to_bson())
    database.store.setdefault("roles", []).append(role.to_bson())
    database.store.setdefault("memberships", []).append(membership.to_bson())
    return org, role, membership


def _make_test_app(
    database: InMemoryDatabase,
    principal: AuthPrincipal,
) -> FastAPI:
    app = FastAPI()

    @app.get("/orgs/{organization_id}/delete")
    async def delete_org(
        authorized: Annotated[
            AuthorizedOrganizationPrincipal,
            Depends(require_permission("organization.delete")),
        ],
    ) -> dict[str, str]:
        return {
            "organization_id": str(authorized.context.organization_id),
            "actor_user_id": str(authorized.context.actor_user_id),
        }

    @app.get("/orgs/{organization_id}/members")
    async def read_members(
        authorized: Annotated[
            AuthorizedOrganizationPrincipal,
            Depends(require_permission("members.read")),
        ],
    ) -> dict[str, str]:
        return {"role": authorized.role.name}

    app.dependency_overrides[get_database] = lambda: database
    app.dependency_overrides[get_completed_principal] = lambda: principal
    return app


@pytest.mark.parametrize("role_name", list(RoleName))
@pytest.mark.asyncio
async def test_all_five_roles_enforce_exact_template_permissions(
    role_name: RoleName,
) -> None:
    database = InMemoryDatabase(transactional=True)
    principal = _make_principal()
    org, _role, _membership = _seed_tenant(
        database, actor_user_id=principal.user.id, role_name=role_name
    )

    authorized = await resolve_organization_principal(
        cast(Any, database), principal, org.id
    )
    expected = frozenset(TEMPLATE_BY_NAME[role_name].permissions)

    assert authorized.context.organization_id == org.id
    assert authorized.context.actor_user_id == principal.user.id
    assert authorized.permissions == expected
    for perm in ALL_PERMISSIONS:
        assert authorized.has_permission(perm) is (perm in expected)


@pytest.mark.parametrize(
    ("status", "onboarding", "deleted", "scope"),
    [
        (UserStatus.SUSPENDED, OnboardingStatus.COMPLETED, False, "full"),
        (UserStatus.DEACTIVATED, OnboardingStatus.COMPLETED, False, "full"),
        (
            UserStatus.PENDING,
            OnboardingStatus.PENDING_PHONE_VERIFICATION,
            False,
            "full",
        ),
        (UserStatus.ACTIVE, OnboardingStatus.COMPLETED, True, "full"),
        (UserStatus.ACTIVE, OnboardingStatus.COMPLETED, False, "registration"),
    ],
)
@pytest.mark.asyncio
async def test_rejects_ineligible_users_and_scopes(
    status: UserStatus,
    onboarding: OnboardingStatus,
    deleted: bool,
    scope: str,
) -> None:
    database = InMemoryDatabase(transactional=True)
    principal = _make_principal(
        status=status, onboarding=onboarding, deleted=deleted, scope=scope
    )
    org, _role, _membership = _seed_tenant(database, actor_user_id=principal.user.id)

    with pytest.raises(HTTPException) as exc:
        await resolve_organization_principal(cast(Any, database), principal, org.id)
    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    "membership_status",
    [
        MembershipStatus.INVITED,
        MembershipStatus.SUSPENDED,
        MembershipStatus.REMOVED,
    ],
)
@pytest.mark.asyncio
async def test_rejects_non_active_memberships(
    membership_status: MembershipStatus,
) -> None:
    database = InMemoryDatabase(transactional=True)
    principal = _make_principal()
    org, _role, _membership = _seed_tenant(
        database,
        actor_user_id=principal.user.id,
        membership_status=membership_status,
    )

    with pytest.raises(HTTPException) as exc:
        await resolve_organization_principal(cast(Any, database), principal, org.id)
    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    ("org_status", "org_deleted"),
    [
        (OrganizationStatus.SUSPENDED, False),
        (OrganizationStatus.CLOSED, False),
        (OrganizationStatus.ACTIVE, True),
    ],
)
@pytest.mark.asyncio
async def test_rejects_inactive_or_deleted_organizations(
    org_status: OrganizationStatus,
    org_deleted: bool,
) -> None:
    database = InMemoryDatabase(transactional=True)
    principal = _make_principal()
    org, _role, _membership = _seed_tenant(
        database,
        actor_user_id=principal.user.id,
        org_status=org_status,
        org_deleted=org_deleted,
    )

    with pytest.raises(HTTPException) as exc:
        await resolve_organization_principal(cast(Any, database), principal, org.id)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_prevents_cross_tenant_org_switching_and_role_references() -> None:
    database = InMemoryDatabase(transactional=True)
    principal = _make_principal()
    _org_a, _role_a, _mem_a = _seed_tenant(
        database, actor_user_id=principal.user.id, slug="org-a"
    )
    # Org B belongs to another user.
    org_b, _role_b, _mem_b = _seed_tenant(
        database, actor_user_id=ObjectId(), slug="org-b"
    )

    with pytest.raises(HTTPException) as exc:
        await resolve_organization_principal(cast(Any, database), principal, org_b.id)
    assert exc.value.status_code == 403

    # Even if a membership points to a role belonging to another tenant, deny.
    org_c, _role_c, _mem_c = _seed_tenant(
        database,
        actor_user_id=principal.user.id,
        role_org_override=org_b.id,
        slug="org-c",
    )
    with pytest.raises(HTTPException) as role_exc:
        await resolve_organization_principal(cast(Any, database), principal, org_c.id)
    assert role_exc.value.status_code == 403


@pytest.mark.asyncio
async def test_prevents_privilege_escalation_when_granting_or_assigning_roles() -> None:
    database = InMemoryDatabase(transactional=True)
    admin_principal = _make_principal()
    org, _admin_role, _mem = _seed_tenant(
        database,
        actor_user_id=admin_principal.user.id,
        role_name=RoleName.ADMINISTRATOR,
    )
    authorized_admin = await resolve_organization_principal(
        cast(Any, database), admin_principal, org.id
    )

    # Administrator lacks organization.delete (Owner-only).
    with pytest.raises(HTTPException) as exc:
        assert_can_grant_permissions(
            authorized_admin, frozenset({"organization.delete"})
        )
    assert exc.value.status_code == 403

    owner_role = RoleDocument(
        id=ObjectId(),
        organization_id=org.id,
        name=RoleName.OWNER.value,
        normalized_name=RoleName.OWNER.value.casefold(),
        permissions=frozenset(TEMPLATE_BY_NAME[RoleName.OWNER].permissions),
        is_system_role=True,
    )
    with pytest.raises(HTTPException) as assign_exc:
        assert_can_assign_role(authorized_admin, owner_role)
    assert assign_exc.value.status_code == 403

    # Same-tenant lower-privilege role is allowed.
    agent_role = RoleDocument(
        id=ObjectId(),
        organization_id=org.id,
        name=RoleName.AGENT.value,
        normalized_name=RoleName.AGENT.value.casefold(),
        permissions=frozenset(TEMPLATE_BY_NAME[RoleName.AGENT].permissions),
        is_system_role=True,
    )
    assert_can_assign_role(authorized_admin, agent_role)

    # Role from another tenant is always denied even with fewer permissions.
    foreign_agent_role = agent_role.model_copy(
        update={"id": ObjectId(), "organization_id": ObjectId()}
    )
    with pytest.raises(HTTPException) as foreign_exc:
        assert_can_assign_role(authorized_admin, foreign_agent_role)
    assert foreign_exc.value.status_code == 403


def test_require_permission_dependency_enforces_rbac_via_http() -> None:
    database = InMemoryDatabase(transactional=True)
    principal = _make_principal()
    org, _role, _mem = _seed_tenant(
        database,
        actor_user_id=principal.user.id,
        role_name=RoleName.VIEWER,
    )
    app = _make_test_app(database, principal)
    client = TestClient(app)

    allowed = client.get(f"/orgs/{org.id}/members")
    assert allowed.status_code == 200
    assert allowed.json() == {"role": "Viewer"}

    denied = client.get(f"/orgs/{org.id}/delete")
    assert denied.status_code == 403

    invalid_org = client.get("/orgs/not-a-valid-object-id-00/members")
    assert invalid_org.status_code == 403
