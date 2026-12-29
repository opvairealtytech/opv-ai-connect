from pydantic import model_validator

from app.db.base import InputModel, MongoObjectId, UTCDateTime
from app.modules.memberships.models import MembershipDocument, MembershipStatus


class MembershipCreate(InputModel):
    user_id: MongoObjectId
    role_id: MongoObjectId


class MembershipUpdate(InputModel):
    role_id: MongoObjectId | None = None
    status: MembershipStatus | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> "MembershipUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        for name in ("role_id", "status"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class MembershipResponse(InputModel):
    id: MongoObjectId
    user_id: MongoObjectId
    role_id: MongoObjectId
    status: MembershipStatus
    joined_at: UTCDateTime | None
    created_at: UTCDateTime
    updated_at: UTCDateTime

    @classmethod
    def from_document(cls, document: MembershipDocument) -> "MembershipResponse":
        return cls.model_validate(
            document.model_dump(
                mode="python",
                exclude={"organization_id", "invited_by"},
            )
        )
