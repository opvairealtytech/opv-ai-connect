from enum import StrEnum

from pydantic import Field

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime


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
