"""Pydantic request and response schemas for authentication."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth.models import (
    OtpChannel,
    normalize_country_code,
    normalize_email,
    normalize_website,
    validate_otp_code,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


class CheckEmailRequest(StrictModel):
    email: str

    @field_validator("email")
    @classmethod
    def _v_email(cls, v: str) -> str:
        return normalize_email(v)


class CheckEmailResponse(BaseModel):
    eligible: bool
    message: str | None = None


class RegistrationDetailsPayload(StrictModel):
    email: str
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    country_code: str
    company_website: str
    marketing_consent: bool = False
    terms_accepted: Literal[True]

    @field_validator("email")
    @classmethod
    def _v_email(cls, v: str) -> str:
        return normalize_email(v)

    @field_validator("country_code")
    @classmethod
    def _v_country(cls, v: str) -> str:
        return normalize_country_code(v)

    @field_validator("company_website")
    @classmethod
    def _v_website(cls, v: str) -> str:
        return normalize_website(v)


class RegistrationUpdateDetailsRequest(StrictModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    country_code: str
    company_website: str
    marketing_consent: bool = False

    @field_validator("country_code")
    @classmethod
    def _v_country(cls, v: str) -> str:
        return normalize_country_code(v)

    @field_validator("company_website")
    @classmethod
    def _v_website(cls, v: str) -> str:
        return normalize_website(v)


class RegistrationChangeEmailRequest(StrictModel):
    email: str

    @field_validator("email")
    @classmethod
    def _v_email(cls, v: str) -> str:
        return normalize_email(v)


class RegistrationPhoneRequest(StrictModel):
    country_code: str
    phone_number: str = Field(min_length=4, max_length=32)

    @field_validator("country_code")
    @classmethod
    def _v_country(cls, v: str) -> str:
        return normalize_country_code(v)


class OtpVerifyRequest(StrictModel):
    challenge_id: str = Field(min_length=8, max_length=128)
    code: str

    @field_validator("code")
    @classmethod
    def _v_code(cls, v: str) -> str:
        return validate_otp_code(v)


class RegistrationResendRequest(StrictModel):
    channel: OtpChannel


class OtpChallengeResponse(BaseModel):
    status: Literal["accepted"] = "accepted"
    challenge_id: str
    channel: OtpChannel
    expires_in: int
    resend_available_in: int


class RegistrationResumeResponse(BaseModel):
    step: Literal["email-code", "phone", "phone-code"]
    email: str
    first_name: str
    last_name: str
    country_code: str
    company_website: str
    marketing_consent: bool
    email_verified: bool
    phone_number: str | None = None
    phone_verified: bool
    email_challenge_id: str | None = None
    phone_challenge_id: str | None = None
    resend_available_in: int = 0


class RegistrationDetailsUpdateResponse(BaseModel):
    status: Literal["updated"] = "updated"
    email_verified: bool


# ---------------------------------------------------------------------------
# Login & Sessions
# ---------------------------------------------------------------------------


class LoginOtpRequest(StrictModel):
    channel: OtpChannel
    email: str | None = None
    phone_number: str | None = None
    country_code: str | None = None


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    csrf_token: str | None = None


class CsrfResponse(BaseModel):
    csrf_token: str


class UserProfileResponse(BaseModel):
    id: str
    email: str
    first_name: str
    last_name: str
    full_name: str
    phone_number: str
    country_code: str
    company_website: str
    marketing_consent: bool
    email_verified: bool
    phone_verified: bool
    status: str
    created_at: datetime
    recent_auth_valid_until: datetime | None = None


class UpdateProfileRequest(StrictModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    country_code: str
    company_website: str
    marketing_consent: bool = False

    @field_validator("country_code")
    @classmethod
    def _v_country(cls, v: str) -> str:
        return normalize_country_code(v)

    @field_validator("company_website")
    @classmethod
    def _v_website(cls, v: str) -> str:
        return normalize_website(v)


class SessionItem(BaseModel):
    id: str
    device_label: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    is_current: bool


class LoginHistoryItem(BaseModel):
    id: str
    event_type: str
    outcome: str
    channel: str | None = None
    device_label: str | None = None
    detail: str | None = None
    created_at: datetime


# ---------------------------------------------------------------------------
# Step-Up & Contact Change
# ---------------------------------------------------------------------------


class StepUpRequest(StrictModel):
    channel: OtpChannel


class ContactChangeRequest(StrictModel):
    channel: OtpChannel
    new_email: str | None = None
    country_code: str | None = None
    new_phone_number: str | None = None


class ContactChangeChallengeResponse(BaseModel):
    status: Literal["accepted"] = "accepted"
    request_id: str
    challenge_id: str
    channel: OtpChannel
    expires_in: int
    resend_available_in: int


class ContactChangeVerifyRequest(StrictModel):
    request_id: str = Field(min_length=8, max_length=128)
    challenge_id: str = Field(min_length=8, max_length=128)
    code: str

    @field_validator("code")
    @classmethod
    def _v_code(cls, v: str) -> str:
        return validate_otp_code(v)


class ContactChangeCancelRequest(StrictModel):
    request_id: str = Field(min_length=8, max_length=128)
