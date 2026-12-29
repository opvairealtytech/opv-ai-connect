from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import HttpUrl, model_validator

from app.db.base import InputModel, MongoObjectId, UTCDateTime
from app.db.fields import (
    CountryCode,
    DisplayName,
    EmailAddress,
    OrganizationSlug,
    PhoneNumber,
)
from app.modules.organizations.models import OrganizationDocument, OrganizationStatus


class OrganizationCreate(InputModel):
    name: DisplayName
    legal_name: DisplayName | None = None
    slug: OrganizationSlug
    industry: DisplayName | None = None
    business_email: EmailAddress | None = None
    business_phone: PhoneNumber | None = None
    website: HttpUrl | None = None
    country: CountryCode | None = None
    timezone: str = "UTC"

    @model_validator(mode="after")
    def validate_timezone(self) -> "OrganizationCreate":
        _validate_timezone(self.timezone)
        return self


class OrganizationUpdate(InputModel):
    name: DisplayName | None = None
    legal_name: DisplayName | None = None
    slug: OrganizationSlug | None = None
    industry: DisplayName | None = None
    business_email: EmailAddress | None = None
    business_phone: PhoneNumber | None = None
    website: HttpUrl | None = None
    country: CountryCode | None = None
    timezone: str | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> "OrganizationUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        for name in ("name", "slug", "timezone"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        if self.timezone is not None:
            _validate_timezone(self.timezone)
        return self


class OrganizationResponse(InputModel):
    id: MongoObjectId
    name: DisplayName
    legal_name: DisplayName | None
    slug: OrganizationSlug
    industry: DisplayName | None
    business_email: EmailAddress | None
    business_phone: PhoneNumber | None
    website: HttpUrl | None
    country: CountryCode | None
    timezone: str
    status: OrganizationStatus
    created_at: UTCDateTime
    updated_at: UTCDateTime

    @classmethod
    def from_document(cls, document: OrganizationDocument) -> "OrganizationResponse":
        return cls.model_validate(
            document.model_dump(mode="python", exclude={"created_by", "deleted_at"})
        )


def _validate_timezone(timezone: str) -> None:
    if timezone == "UTC":
        return
    try:
        ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("timezone must be a valid IANA timezone") from None
