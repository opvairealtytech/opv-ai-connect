from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.db.base import InputModel, MongoDocument, MongoObjectId, UTCDateTime, utc_now

AuditReason = Literal[
    "organization_updated",
    "user_updated",
    "membership_invited",
    "membership_updated",
    "role_created",
    "role_updated",
]

AuditField = Literal[
    "name",
    "legal_name",
    "slug",
    "industry",
    "business_email",
    "business_phone",
    "website",
    "country",
    "timezone",
    "email",
    "full_name",
    "phone_number",
    "avatar_url",
    "status",
    "role_id",
    "permissions",
    "description",
]

_ALLOWED_SOURCES = frozenset({"api", "worker", "system"})
_ALLOWED_RESULTS = frozenset({"success", "failure"})
_ALLOWED_REASONS = frozenset(
    {
        "organization_updated",
        "user_updated",
        "membership_invited",
        "membership_updated",
        "role_created",
        "role_updated",
    }
)
_ALLOWED_CHANGED_FIELDS = frozenset(
    {
        "name",
        "legal_name",
        "slug",
        "industry",
        "business_email",
        "business_phone",
        "website",
        "country",
        "timezone",
        "email",
        "full_name",
        "phone_number",
        "avatar_url",
        "status",
        "role_id",
        "permissions",
        "description",
    }
)
AuditAction = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=3,
        max_length=128,
        pattern=r"^[a-z][a-z0-9_.-]+$",
    ),
]


class ResourceType(StrEnum):
    USER = "user"
    ORGANIZATION = "organization"
    MEMBERSHIP = "membership"
    ROLE = "role"


class AuditMetadata(InputModel):
    source: Literal["api", "worker", "system"] | None = None
    result: Literal["success", "failure"] | None = None
    reason_code: AuditReason | None = None
    changed_fields: tuple[AuditField, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def allow_safe_values_only(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return {}
        safe: dict[str, object] = {}
        source = value.get("source")
        if isinstance(source, str) and source in _ALLOWED_SOURCES:
            safe["source"] = source
        result = value.get("result")
        if isinstance(result, str) and result in _ALLOWED_RESULTS:
            safe["result"] = result
        reason = value.get("reason_code")
        if isinstance(reason, str) and reason in _ALLOWED_REASONS:
            safe["reason_code"] = reason
        changed_fields = value.get("changed_fields")
        if isinstance(changed_fields, (list, tuple, set, frozenset)):
            safe["changed_fields"] = tuple(
                field
                for field in changed_fields
                if isinstance(field, str) and field in _ALLOWED_CHANGED_FIELDS
            )
        return safe


class AuditLogDocument(MongoDocument):
    organization_id: MongoObjectId
    actor_user_id: MongoObjectId
    action: AuditAction
    resource_type: ResourceType
    resource_id: MongoObjectId
    request_id: str = Field(min_length=1, max_length=128)
    sanitized_metadata: AuditMetadata = Field(default_factory=AuditMetadata)
    created_at: UTCDateTime = Field(default_factory=utc_now)
