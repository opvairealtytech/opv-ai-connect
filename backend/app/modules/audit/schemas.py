from pydantic import Field

from app.db.base import InputModel, MongoObjectId, UTCDateTime
from app.modules.audit.models import (
    AuditAction,
    AuditLogDocument,
    AuditMetadata,
    ResourceType,
)


class AuditLogCreate(InputModel):
    action: AuditAction
    resource_type: ResourceType
    resource_id: MongoObjectId
    request_id: str = Field(strict=True, min_length=1, max_length=128)
    sanitized_metadata: AuditMetadata = Field(default_factory=AuditMetadata)


class AuditLogResponse(InputModel):
    id: MongoObjectId
    actor_user_id: MongoObjectId
    action: AuditAction
    resource_type: ResourceType
    resource_id: MongoObjectId
    request_id: str
    sanitized_metadata: AuditMetadata
    created_at: UTCDateTime

    @classmethod
    def from_document(cls, document: AuditLogDocument) -> "AuditLogResponse":
        return cls.model_validate(
            document.model_dump(mode="python", exclude={"organization_id"})
        )
