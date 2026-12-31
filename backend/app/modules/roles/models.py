from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime, utc_now
from app.db.fields import DisplayName

PermissionId = Literal[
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
]


class RoleDocument(MongoDocument):
    organization_id: MongoObjectId
    name: DisplayName
    normalized_name: str
    description: str | None = None
    permissions: frozenset[PermissionId] = frozenset()
    is_system_role: bool = False
    created_at: UTCDateTime = Field(default_factory=utc_now)
    updated_at: UTCDateTime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def name_matches_normalized_name(self) -> "RoleDocument":
        if self.normalized_name != self.name.casefold():
            raise ValueError("normalized_name must match name")
        return self


class RoleName(StrEnum):
    OWNER = "Owner"
    ADMINISTRATOR = "Administrator"
    MANAGER = "Manager"
    AGENT = "Agent"
    VIEWER = "Viewer"
