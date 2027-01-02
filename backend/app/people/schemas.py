"""Workspace customer contacts and independent business opportunities."""

import re
from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.auth.models import normalize_email, normalize_phone_number

LeadStage = Literal["new", "contacted", "qualified", "won", "lost"]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ContactFields(StrictInput):
    display_name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    phone_number: str | None = Field(default=None, max_length=16)
    company: str = Field(default="", max_length=120)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str | None) -> str | None:
        return normalize_email(value) if value is not None else None

    @field_validator("phone_number")
    @classmethod
    def valid_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if re.fullmatch(r"\+[1-9]\d{7,14}", value) is None:
            raise ValueError("Use international phone format, such as +919876543210.")
        return normalize_phone_number(value)

    @model_validator(mode="after")
    def require_identity(self) -> Self:
        if self.email is None and self.phone_number is None:
            raise ValueError("Enter an email or phone number.")
        return self


class ContactUpdate(ContactFields):
    revision: int = Field(ge=1, strict=True)


class ContactResponse(BaseModel):
    id: str
    organization_id: str
    display_name: str
    email: str | None
    phone_number: str | None
    company: str
    outreach_status: Literal["unverified"]
    revision: int
    created_at: datetime
    updated_at: datetime


class ContactList(BaseModel):
    items: list[ContactResponse]
    next_offset: int | None = None


class LeadFields(StrictInput):
    title: str = Field(min_length=1, max_length=160)
    stage: LeadStage = "new"
    notes: str = Field(default="", max_length=2000)


class LeadCreate(LeadFields):
    contact_id: UUID


class LeadUpdate(LeadFields):
    revision: int = Field(ge=1, strict=True)


class LeadResponse(BaseModel):
    id: str
    organization_id: str
    contact_id: str
    title: str
    stage: LeadStage
    notes: str
    revision: int
    created_at: datetime
    updated_at: datetime


class LeadList(BaseModel):
    items: list[LeadResponse]
    next_offset: int | None = None
