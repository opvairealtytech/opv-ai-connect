from pydantic import model_validator

from app.db.base import InputModel, MongoObjectId, UTCDateTime
from app.db.fields import DisplayName
from app.modules.roles.models import PermissionId, RoleDocument


class RoleCreate(InputModel):
    name: DisplayName
    description: DisplayName | None = None
    permissions: frozenset[PermissionId] = frozenset()


class RoleUpdate(InputModel):
    name: DisplayName | None = None
    description: DisplayName | None = None
    permissions: frozenset[PermissionId] | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> "RoleUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        for name in ("name", "permissions"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class RoleResponse(InputModel):
    id: MongoObjectId
    name: DisplayName
    description: DisplayName | None
    permissions: frozenset[PermissionId]
    is_system_role: bool
    created_at: UTCDateTime
    updated_at: UTCDateTime

    @classmethod
    def from_document(cls, document: RoleDocument) -> "RoleResponse":
        return cls.model_validate(
            document.model_dump(
                mode="python",
                exclude={"organization_id", "normalized_name"},
            )
        )
