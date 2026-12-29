"""Multi-tenant authorization context and RBAC permission dependencies."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from bson import ObjectId
from fastapi import Depends, HTTPException, Path, status

from app.db.base import MongoObjectId
from app.db.dependencies import get_database
from app.db.repository import Database
from app.db.tenant import OrganizationContext
from app.modules.auth.dependencies import get_completed_principal
from app.modules.auth.service import AuthPrincipal
from app.modules.memberships.models import MembershipDocument, MembershipStatus
from app.modules.memberships.repository import MembershipRepository
from app.modules.organizations.models import OrganizationDocument, OrganizationStatus
from app.modules.organizations.repository import OrganizationRepository
from app.modules.roles.models import PermissionId, RoleDocument
from app.modules.roles.repository import RoleRepository
from app.modules.users.models import OnboardingStatus, UserStatus


@dataclass(frozen=True, slots=True)
class AuthorizedOrganizationPrincipal:
    """Verified caller identity, active tenant membership, and role permissions.

    Constructed exclusively by backend authorization code from MongoDB records;
    never built from client-supplied roles, permissions, or actor fields.
    """

    principal: AuthPrincipal
    organization: OrganizationDocument
    membership: MembershipDocument
    role: RoleDocument
    context: OrganizationContext

    @property
    def permissions(self) -> frozenset[PermissionId]:
        return self.role.permissions

    def has_permission(self, permission: PermissionId) -> bool:
        return permission in self.role.permissions


def _deny(detail: str = "Forbidden") -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


async def resolve_organization_principal(
    database: Database,
    principal: AuthPrincipal,
    organization_id: MongoObjectId,
) -> AuthorizedOrganizationPrincipal:
    """Derive ``OrganizationContext`` and permissions from verified records.

    Rejects non-full-scope sessions, suspended/deleted/incomplete users,
    inactive/deleted organizations, missing/invited/suspended/removed
    memberships, and cross-tenant role references with a generic HTTP 403.
    """
    user = principal.user
    if (
        principal.scope != "full"
        or user.status is not UserStatus.ACTIVE
        or user.deleted_at is not None
        or user.onboarding_status is not OnboardingStatus.COMPLETED
    ):
        raise _deny()

    context = OrganizationContext(
        organization_id=organization_id,
        actor_user_id=user.id,
    )
    organization = await OrganizationRepository(database).get(context)
    if (
        organization is None
        or organization.status is not OrganizationStatus.ACTIVE
        or organization.deleted_at is not None
    ):
        raise _deny()

    membership = await MembershipRepository(database).get_for_user(context, user.id)
    if membership is None or membership.status is not MembershipStatus.ACTIVE:
        raise _deny()

    role = await RoleRepository(database).get(context, membership.role_id)
    if role is None or role.organization_id != organization.id:
        raise _deny()

    return AuthorizedOrganizationPrincipal(
        principal=principal,
        organization=organization,
        membership=membership,
        role=role,
        context=context,
    )


def assert_can_grant_permissions(
    authorized: AuthorizedOrganizationPrincipal,
    requested_permissions: frozenset[PermissionId],
) -> None:
    """Prevent privilege escalation by denying permissions the caller lacks."""
    if not requested_permissions.issubset(authorized.permissions):
        raise _deny("Insufficient permissions to grant requested role privileges")


def assert_can_assign_role(
    authorized: AuthorizedOrganizationPrincipal,
    target_role: RoleDocument,
) -> None:
    """Ensure ``target_role`` belongs to the same tenant and does not escalate."""
    if target_role.organization_id != authorized.context.organization_id:
        raise _deny("Role is not available in this organization")
    assert_can_grant_permissions(authorized, target_role.permissions)


def parse_organization_id(
    organization_id: Annotated[str, Path(min_length=24, max_length=24)],
) -> MongoObjectId:
    if not ObjectId.is_valid(organization_id):
        raise _deny()
    return ObjectId(organization_id)


async def get_organization_principal(
    organization_id: Annotated[MongoObjectId, Depends(parse_organization_id)],
    principal: Annotated[AuthPrincipal, Depends(get_completed_principal)],
    database: Annotated[Database, Depends(get_database)],
) -> AuthorizedOrganizationPrincipal:
    """FastAPI dependency returning a verified tenant-scoped principal."""
    return await resolve_organization_principal(database, principal, organization_id)


def require_permission(
    permission: PermissionId,
) -> Callable[
    [AuthorizedOrganizationPrincipal],
    Awaitable[AuthorizedOrganizationPrincipal],
]:
    """Return a FastAPI dependency requiring ``permission`` in the active org."""

    async def _dependency(
        authorized: Annotated[
            AuthorizedOrganizationPrincipal,
            Depends(get_organization_principal),
        ],
    ) -> AuthorizedOrganizationPrincipal:
        if not authorized.has_permission(permission):
            raise _deny("Insufficient permissions")
        return authorized

    return _dependency
