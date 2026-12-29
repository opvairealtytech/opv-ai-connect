from pydantic import HttpUrl, model_validator

from app.db.base import InputModel, MongoObjectId, UTCDateTime
from app.db.fields import DisplayName, EmailAddress, PhoneNumber
from app.modules.users.models import (
    OnboardingStatus,
    UserDocument,
    UserStatus,
)


class UserCreate(InputModel):
    email: EmailAddress
    full_name: DisplayName
    phone_number: PhoneNumber | None = None
    avatar_url: HttpUrl | None = None


class UserUpdate(InputModel):
    email: EmailAddress | None = None
    full_name: DisplayName | None = None
    phone_number: PhoneNumber | None = None
    avatar_url: HttpUrl | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> "UserUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        if self.email is None and "email" in self.model_fields_set:
            raise ValueError("email cannot be null")
        if self.full_name is None and "full_name" in self.model_fields_set:
            raise ValueError("full_name cannot be null")
        return self


class UserResponse(InputModel):
    id: MongoObjectId
    email: EmailAddress
    full_name: DisplayName
    first_name: DisplayName | None
    last_name: DisplayName | None
    country_code: str | None
    company_website: HttpUrl | None
    marketing_consent: bool
    marketing_consent_at: UTCDateTime | None
    terms_accepted_at: UTCDateTime | None
    terms_version: str | None
    phone_number: PhoneNumber | None
    avatar_url: HttpUrl | None
    email_verified_at: UTCDateTime | None
    phone_verified_at: UTCDateTime | None
    status: UserStatus
    onboarding_status: OnboardingStatus
    last_login_at: UTCDateTime | None
    created_at: UTCDateTime
    updated_at: UTCDateTime

    @classmethod
    def from_document(cls, document: UserDocument) -> "UserResponse":
        return cls.model_validate(
            document.model_dump(
                mode="python", exclude={"normalized_email", "deleted_at"}
            )
        )
