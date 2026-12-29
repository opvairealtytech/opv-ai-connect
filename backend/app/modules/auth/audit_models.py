from enum import StrEnum

from pydantic import Field

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime


class AuthAuditEventType(StrEnum):
    REGISTRATION_REQUESTED = "registration_requested"
    VERIFICATION_REQUESTED = "verification_requested"
    VERIFICATION_SUCCEEDED = "verification_succeeded"
    VERIFICATION_FAILED = "verification_failed"
    VERIFICATION_RESENT = "verification_resent"
    RATE_LIMIT_EXCEEDED = "rate_limit_exceeded"
    LOGIN_REQUESTED = "login_requested"
    LOGIN_SUCCEEDED = "login_succeeded"
    SESSION_REVOKED = "session_revoked"
    REFRESH_REUSE_DETECTED = "refresh_reuse_detected"
    CONTACT_CHANGE_REQUESTED = "contact_change_requested"
    CONTACT_CHANGE_SUCCEEDED = "contact_change_succeeded"
    CONTACT_CHANGE_FAILED = "contact_change_failed"
    CONTACT_CHANGE_CANCELLED = "contact_change_cancelled"
    SUSPICIOUS_ACTIVITY_DETECTED = "suspicious_activity_detected"
    NOTIFICATION_SENT = "notification_sent"
    NOTIFICATION_FAILED = "notification_failed"
    STEP_UP_REQUESTED = "step_up_requested"
    STEP_UP_SUCCEEDED = "step_up_succeeded"
    STEP_UP_FAILED = "step_up_failed"


class AuthAuditEventDocument(MongoDocument):
    event_type: AuthAuditEventType
    outcome: str = Field(min_length=1, max_length=32)
    actor_user_id: MongoObjectId | None = None
    normalized_email_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
        pattern=r"^[a-fA-F0-9]{64}$",
    )
    ip_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
        pattern=r"^[a-fA-F0-9]{64}$",
    )
    request_id: str = Field(min_length=1, max_length=128)
    reason_code: str | None = Field(default=None, min_length=1, max_length=128)
    channel: str | None = Field(default=None, max_length=16)
    device_type: str | None = Field(default=None, max_length=16)
    browser_name: str | None = Field(default=None, max_length=64)
    browser_version: str | None = Field(default=None, max_length=32)
    os_name: str | None = Field(default=None, max_length=64)
    os_version: str | None = Field(default=None, max_length=32)
    created_at: UTCDateTime
