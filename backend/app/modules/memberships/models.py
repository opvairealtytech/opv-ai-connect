from enum import StrEnum

from pydantic import Field

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime, utc_now


class MembershipStatus(StrEnum):
    INVITED = "invited"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REMOVED = "removed"


class MembershipDocument(MongoDocument):
    organization_id: MongoObjectId
    user_id: MongoObjectId
    role_id: MongoObjectId
    status: MembershipStatus = MembershipStatus.INVITED
    invited_by: MongoObjectId | None = None
    joined_at: UTCDateTime | None = None
    created_at: UTCDateTime = Field(default_factory=utc_now)
    updated_at: UTCDateTime = Field(default_factory=utc_now)
