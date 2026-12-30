from enum import StrEnum

from pydantic import Field

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime


class InvitationStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class OrganizationInvitationDocument(MongoDocument):
    organization_id: MongoObjectId
    email: str
    normalized_email: str
    role_digest: str
    role_id: MongoObjectId
    invited_by: MongoObjectId
    token_digest: str
    status: InvitationStatus = InvitationStatus.PENDING
    expires_at: UTCDateTime
    resend_count: int = Field(default=0, ge=0)
    last_sent_at: UTCDateTime
    accepted_at: UTCDateTime | None = None
    accepted_user_id: MongoObjectId | None = None
    cancelled_at: UTCDateTime | None = None
    created_at: UTCDateTime
    updated_at: UTCDateTime


class InvitationOutboxStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    SENT = "sent"
    FAILED = "failed"


class InvitationOutboxDocument(MongoDocument):
    invitation_id: MongoObjectId
    organization_id: MongoObjectId
    invited_by: MongoObjectId
    generation: int = Field(ge=0)
    delivery_id: str
    channel: str = "email"
    encrypted_recipient: str
    encrypted_message: str
    status: InvitationOutboxStatus = InvitationOutboxStatus.PENDING
    attempts: int = Field(default=0, ge=0)
    available_at: UTCDateTime
    expires_at: UTCDateTime
    lease_until: UTCDateTime | None = None
    lease_token: str | None = None
    created_at: UTCDateTime
    updated_at: UTCDateTime
    provider_reference: str | None = Field(default=None, max_length=128)
    provider_status: str | None = Field(default=None, max_length=32)
    provider_event_id: str | None = Field(default=None, max_length=128)
    provider_event_at: UTCDateTime | None = None
    provider_event_rank: int = Field(default=0, ge=0)
