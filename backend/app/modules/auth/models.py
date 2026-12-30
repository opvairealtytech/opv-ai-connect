from enum import StrEnum

from pydantic import Field

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime, utc_now


class VerificationPurpose(StrEnum):
    EMAIL_VERIFICATION = "email_verification"


class OtpChannel(StrEnum):
    EMAIL = "email"
    PHONE = "phone"


class OtpPurpose(StrEnum):
    REGISTRATION_EMAIL = "registration_email"
    REGISTRATION_PHONE = "registration_phone"
    LOGIN_EMAIL = "login_email"
    LOGIN_PHONE = "login_phone"
    CONTACT_EXISTING_EMAIL = "contact_existing_email"
    CONTACT_NEW_EMAIL = "contact_new_email"
    CONTACT_EXISTING_MOBILE = "contact_existing_mobile"
    CONTACT_NEW_MOBILE = "contact_new_mobile"
    STEP_UP_EMAIL = "step_up_email"
    STEP_UP_PHONE = "step_up_phone"


class OtpDeliveryStage(StrEnum):
    RESOLUTION = "resolution"
    DELIVERY = "delivery"


class OtpDeliveryStatus(StrEnum):
    PENDING_RESOLUTION = "pending_resolution"
    PENDING_DELIVERY = "pending_delivery"
    PROCESSING = "processing"
    SENT = "sent"
    SUPPRESSED = "suppressed"
    FAILED = "failed"


class OtpDeliveryErrorCode(StrEnum):
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    PROVIDER_NOT_CONFIGURED = "provider_not_configured"
    PAYLOAD_INVALID = "payload_invalid"
    ATTEMPTS_EXHAUSTED = "attempts_exhausted"


class EmailVerificationTokenDocument(MongoDocument):
    user_id: MongoObjectId
    token_digest: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[a-fA-F0-9]{64}$",
    )
    purpose: VerificationPurpose
    created_at: UTCDateTime
    expires_at: UTCDateTime
    consumed_at: UTCDateTime | None = None
    invalidated_at: UTCDateTime | None = None


class OtpChallengeDocument(MongoDocument):
    challenge_id: str = Field(min_length=32, max_length=64)
    user_id: MongoObjectId
    channel: OtpChannel
    purpose: OtpPurpose
    identifier_digest: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    otp_digest: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    attempt_count: int = Field(default=0, ge=0)
    created_at: UTCDateTime = Field(default_factory=utc_now)
    expires_at: UTCDateTime
    consumed_at: UTCDateTime | None = None
    invalidated_at: UTCDateTime | None = None


class ActiveOtpChallengeDocument(MongoDocument):
    identity_digest: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    channel: OtpChannel
    purpose: OtpPurpose
    generation: int = Field(ge=1)
    challenge_id: str = Field(min_length=32, max_length=64)
    user_id: MongoObjectId | None = None
    otp_digest: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    attempt_count: int = Field(default=0, ge=0)
    created_at: UTCDateTime = Field(default_factory=utc_now)
    updated_at: UTCDateTime = Field(default_factory=utc_now)
    expires_at: UTCDateTime
    consumed_at: UTCDateTime | None = None
    invalidated_at: UTCDateTime | None = None
    contact_change_id: str | None = Field(default=None, max_length=64)
    contact_stage: str | None = Field(default=None, max_length=16)
    session_id: MongoObjectId | None = None


class AuthOtpDeliveryDocument(MongoDocument):
    challenge_id: str = Field(min_length=32, max_length=64)
    generation: int | None = Field(default=None, ge=1)
    user_id: MongoObjectId | None = None
    channel: OtpChannel
    purpose: OtpPurpose
    identity_digest: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    encrypted_identity: str | None = None
    encrypted_registration: str | None = None
    otp_digest: str | None = Field(
        default=None,
        pattern=r"^[a-fA-F0-9]{64}$",
    )
    encrypted_code: str | None = None
    request_id: str = Field(min_length=1, max_length=128)
    ip_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    stage: OtpDeliveryStage
    status: OtpDeliveryStatus
    delivery_attempts: int = Field(default=0, ge=0)
    available_at: UTCDateTime
    expires_at: UTCDateTime
    lease_until: UTCDateTime | None = None
    lease_token: str | None = Field(default=None, max_length=64)
    delivered_at: UTCDateTime | None = None
    provider_reference: str | None = Field(default=None, max_length=128)
    provider_status: str | None = Field(default=None, max_length=32)
    provider_event_id: str | None = Field(default=None, max_length=128)
    provider_event_at: UTCDateTime | None = None
    provider_event_rank: int = Field(default=0, ge=0)
    last_error_code: OtpDeliveryErrorCode | None = None
    created_at: UTCDateTime
    updated_at: UTCDateTime
    contact_change_id: str | None = Field(default=None, max_length=64)
    contact_stage: str | None = Field(default=None, max_length=16)
    session_id: MongoObjectId | None = None


class AuthSessionDocument(MongoDocument):
    user_id: MongoObjectId
    refresh_generation: int = Field(default=0, ge=0)
    refresh_token_digest: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    identity_digest: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    created_at: UTCDateTime = Field(default_factory=utc_now)
    expires_at: UTCDateTime
    last_used_at: UTCDateTime = Field(default_factory=utc_now)
    last_reauthenticated_at: UTCDateTime | None = None
    revoked_at: UTCDateTime | None = None
    revoked_reason: str | None = Field(default=None, max_length=64)
    device_type: str = Field(default="unknown", max_length=16)
    browser_name: str | None = Field(default=None, max_length=64)
    browser_version: str | None = Field(default=None, max_length=32)
    os_name: str | None = Field(default=None, max_length=64)
    os_version: str | None = Field(default=None, max_length=32)


class ContactChangePurpose(StrEnum):
    EMAIL = "email"
    MOBILE = "mobile"


class ContactChangeStage(StrEnum):
    EXISTING = "existing"
    NEW = "new"


class ContactChangeDocument(MongoDocument):
    challenge_id: str = Field(min_length=32, max_length=64)
    user_id: MongoObjectId
    purpose: ContactChangePurpose
    stage: ContactChangeStage
    operation_id: str = Field(min_length=32, max_length=64)
    current_identity_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    target_identity_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    target_identity_encrypted: str | None = None
    otp_digest: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    attempt_count: int = Field(default=0, ge=0)
    created_at: UTCDateTime = Field(default_factory=utc_now)
    expires_at: UTCDateTime
    consumed_at: UTCDateTime | None = None
    invalidated_at: UTCDateTime | None = None
    completed_at: UTCDateTime | None = None
