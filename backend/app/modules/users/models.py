from enum import StrEnum

from pydantic import Field, HttpUrl, model_validator

from app.db.base import MongoDocument, UTCDateTime, utc_now
from app.db.fields import CountryCode, DisplayName, EmailAddress, PhoneNumber


class UserStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class OnboardingStatus(StrEnum):
    PENDING_EMAIL_VERIFICATION = "pending_email_verification"
    PENDING_PHONE_VERIFICATION = "pending_phone_verification"
    PENDING_ONBOARDING = "pending_onboarding"
    COMPLETED = "completed"
    LEGACY = "legacy"


class UserDocument(MongoDocument):
    email: EmailAddress
    normalized_email: EmailAddress
    full_name: DisplayName
    first_name: DisplayName | None = None
    last_name: DisplayName | None = None
    country_code: CountryCode | None = None
    company_website: HttpUrl | None = None
    marketing_consent: bool = False
    marketing_consent_at: UTCDateTime | None = None
    terms_accepted_at: UTCDateTime | None = None
    terms_version: str | None = None
    phone_number: PhoneNumber | None = None
    avatar_url: HttpUrl | None = None
    email_verified_at: UTCDateTime | None = None
    phone_verified_at: UTCDateTime | None = None
    status: UserStatus = UserStatus.PENDING
    onboarding_status: OnboardingStatus = OnboardingStatus.LEGACY
    last_login_at: UTCDateTime | None = None
    created_at: UTCDateTime = Field(default_factory=utc_now)
    updated_at: UTCDateTime = Field(default_factory=utc_now)
    deleted_at: UTCDateTime | None = None

    @model_validator(mode="after")
    def email_matches_normalized_email(self) -> "UserDocument":
        if self.normalized_email != self.email.casefold():
            raise ValueError("normalized_email must match email")
        return self
