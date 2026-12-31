from dataclasses import dataclass

from app.modules.roles.models import PermissionId, RoleName


@dataclass(frozen=True, slots=True)
class RoleTemplate:
    name: RoleName
    description: str
    permissions: tuple[PermissionId, ...]


DEFAULT_ROLE_TEMPLATES = (
    RoleTemplate(
        RoleName.OWNER,
        "Full organization administration.",
        (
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
        ),
    ),
    RoleTemplate(
        RoleName.ADMINISTRATOR,
        "Manage organization settings, members and roles.",
        (
            "organization.read",
            "organization.update",
            "members.read",
            "members.invite",
            "members.manage",
            "roles.read",
            "roles.manage",
            "audit_logs.read",
            "knowledge.read",
            "knowledge.manage",
        ),
    ),
    RoleTemplate(
        RoleName.MANAGER,
        "Manage team membership and view organization activity.",
        (
            "organization.read",
            "members.read",
            "members.invite",
            "roles.read",
            "audit_logs.read",
            "knowledge.read",
            "knowledge.manage",
        ),
    ),
    RoleTemplate(
        RoleName.AGENT,
        "Read organization and member directory information.",
        ("organization.read", "members.read", "knowledge.read"),
    ),
    RoleTemplate(
        RoleName.VIEWER,
        "Read organization, member and audit information.",
        ("organization.read", "members.read", "audit_logs.read", "knowledge.read"),
    ),
)
