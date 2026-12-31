from datetime import datetime
from typing import Annotated, Literal

import phonenumbers
from pydantic import Field, HttpUrl, model_validator

from app.db.base import InputModel
from app.db.fields import CountryCode, DisplayName, EmailAddress, PhoneNumber


class RegistrationCreate(InputModel):
    email: EmailAddress
    first_name: DisplayName
    last_name: DisplayName
    country_code: CountryCode
    company_website: HttpUrl
    phone_number: PhoneNumber | None = None
    marketing_consent: bool = Field(default=False, strict=True)
    terms_accepted: Literal[True]


class RegistrationEmailOtpRequest(RegistrationCreate):
    channel: Literal["email"] = "email"
    phone_number: PhoneNumber | None = None

    @model_validator(mode="after")
    def validate_optional_phone(self) -> "RegistrationEmailOtpRequest":
        if self.phone_number is None:
            return self
        try:
            parsed = phonenumbers.parse(self.phone_number, self.country_code)
        except phonenumbers.NumberParseException as exc:
            raise ValueError("Invalid mobile number for country") from exc
        if not phonenumbers.is_valid_number(
            parsed
        ) or parsed.country_code != phonenumbers.country_code_for_region(
            self.country_code
        ):
            raise ValueError("Invalid mobile number for country")
        object.__setattr__(
            self,
            "phone_number",
            phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164),
        )
        return self


class RegistrationPhoneOtpRequest(InputModel):
    channel: Literal["phone"]
    country_code: CountryCode
    phone_number: PhoneNumber

    @model_validator(mode="after")
    def validate_phone(self) -> "RegistrationPhoneOtpRequest":
        try:
            parsed = phonenumbers.parse(self.phone_number, self.country_code)
        except phonenumbers.NumberParseException as exc:
            raise ValueError("Invalid mobile number") from exc
        if not phonenumbers.is_valid_number(
            parsed
        ) or parsed.country_code != phonenumbers.country_code_for_region(
            self.country_code
        ):
            raise ValueError("Invalid mobile number")
        object.__setattr__(
            self,
            "phone_number",
            phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164),
        )
        return self


class RegistrationEmailChangeRequest(InputModel):
    challenge_id: str = Field(
        min_length=32,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    email: EmailAddress


class RegistrationEligibilityRequest(InputModel):
    email: EmailAddress


class RegistrationEligibilityResponse(InputModel):
    eligible: bool


class RegistrationPhoneChangeRequest(InputModel):
    country_code: CountryCode
    phone_number: PhoneNumber

    @model_validator(mode="after")
    def validate_phone(self) -> "RegistrationPhoneChangeRequest":
        try:
            parsed = phonenumbers.parse(self.phone_number, self.country_code)
        except phonenumbers.NumberParseException as exc:
            raise ValueError("Invalid mobile number") from exc
        if not phonenumbers.is_valid_number(
            parsed
        ) or parsed.country_code != phonenumbers.country_code_for_region(
            self.country_code
        ):
            raise ValueError("Invalid mobile number for country")
        object.__setattr__(
            self,
            "phone_number",
            phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164),
        )
        return self


class RegistrationStatusResponse(InputModel):
    onboarding_status: str
    email_verified: bool
    phone_verified: bool
    email_challenge_id: str | None = None
    phone_challenge_id: str | None = None


RegistrationOtpRequest = Annotated[
    RegistrationEmailOtpRequest | RegistrationPhoneOtpRequest,
    Field(discriminator="channel"),
]


class LoginEmailOtpRequest(InputModel):
    channel: Literal["email"] = "email"
    email: EmailAddress


class LoginPhoneOtpRequest(InputModel):
    channel: Literal["phone"]
    phone_number: PhoneNumber


LoginOtpRequest = Annotated[
    LoginEmailOtpRequest | LoginPhoneOtpRequest,
    Field(discriminator="channel"),
]


class VerifyOtpRequest(InputModel):
    challenge_id: str = Field(min_length=32, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    code: str = Field(strict=True, min_length=6, max_length=6, pattern=r"^[0-9]{6}$")


class OtpAcceptedResponse(InputModel):
    status: Literal["accepted"] = "accepted"
    challenge_id: str | None = None


class AuthTokenResponse(InputModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    onboarding_status: str
    csrf_token: str | None = None


class CurrentUserResponse(InputModel):
    id: str
    email: EmailAddress
    full_name: DisplayName
    phone_number: PhoneNumber | None
    onboarding_status: str


class SessionResponse(InputModel):
    id: str
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    current: bool = False
    device_type: str
    browser_name: str | None = None
    browser_version: str | None = None
    os_name: str | None = None
    os_version: str | None = None


class SessionListResponse(InputModel):
    sessions: list[SessionResponse]


class LoginHistoryItem(InputModel):
    event_type: str
    outcome: str
    channel: str | None = None
    timestamp: datetime
    device_type: str | None = None
    browser_name: str | None = None
    browser_version: str | None = None
    os_name: str | None = None
    os_version: str | None = None


class LoginHistoryResponse(InputModel):
    items: list[LoginHistoryItem]
    limit: int
    offset: int


class ContactChangeRequest(InputModel):
    purpose: Literal["email", "mobile"]
    new_identity: str


class ContactChangeVerifyRequest(InputModel):
    operation_id: str = Field(min_length=32, max_length=64)
    challenge_id: str = Field(min_length=32, max_length=64)
    code: str = Field(min_length=6, max_length=6, pattern=r"^[0-9]{6}$")


class ContactChangeResponse(InputModel):
    operation_id: str
    challenge_id: str
    stage: Literal["existing", "new"]
    status: Literal["accepted"] = "accepted"


class ContactChangeResendRequest(InputModel):
    operation_id: str = Field(min_length=32, max_length=64)
    purpose: Literal["email", "mobile"]
    stage: Literal["existing", "new"]


class StepUpOtpRequest(InputModel):
    channel: Literal["email", "phone"]


class StepUpVerifiedResponse(InputModel):
    status: Literal["verified"] = "verified"
    last_reauthenticated_at: datetime
