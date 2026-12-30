from enum import StrEnum

from pydantic import Field

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime

# V6 names the operation correlation field contact_change_id. A colon cannot
# occur in the existing URL-safe contact IDs. Authenticate this namespace inside
# both ciphertexts so relabeling a contact job cannot skip its completion check.
SESSION_PREFIX = "session:"


def notification_binding(operation_id: str, user_id: MongoObjectId) -> str:
    if operation_id.startswith(SESSION_PREFIX):
        return f":{user_id}:{operation_id}"
    return ""


class NotificationChannel(StrEnum):
    EMAIL = "email"
    SMS = "sms"


class NotificationStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    SENT = "sent"
    FAILED = "failed"


class NotificationDocument(MongoDocument):
    notification_id: str = Field(min_length=32, max_length=64)
    contact_change_id: str = Field(min_length=32, max_length=64)
    user_id: MongoObjectId
    channel: NotificationChannel
    encrypted_recipient: str
    encrypted_message: str
    status: NotificationStatus = NotificationStatus.PENDING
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
