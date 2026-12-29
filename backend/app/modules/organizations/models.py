from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, HttpUrl, field_validator

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime, utc_now
from app.db.fields import (
    CountryCode,
    DisplayName,
    EmailAddress,
    OrganizationSlug,
    PhoneNumber,
)


class OrganizationStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CLOSED = "closed"


class OrganizationDocument(MongoDocument):
    name: DisplayName
    legal_name: DisplayName | None = None
    slug: OrganizationSlug
    industry: DisplayName | None = None
    business_email: EmailAddress | None = None
    business_phone: PhoneNumber | None = None
    website: HttpUrl | None = None
    country: CountryCode | None = None
    timezone: str = "UTC"
    status: OrganizationStatus = OrganizationStatus.ACTIVE
    created_by: MongoObjectId
    created_at: UTCDateTime = Field(default_factory=utc_now)
    updated_at: UTCDateTime = Field(default_factory=utc_now)
    deleted_at: UTCDateTime | None = None

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, timezone: str) -> str:
        if timezone == "UTC":
            return timezone
        try:
            ZoneInfo(timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("timezone must be a valid IANA timezone") from None
        return timezone
