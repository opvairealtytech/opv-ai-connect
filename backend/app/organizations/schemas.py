"""Workspace contracts; ownership and roles are always server-assigned."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

OrganizationRole = Literal["owner", "admin", "member"]


class OrganizationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if any(not character.isprintable() for character in value):
            raise ValueError("Workspace name must contain printable characters.")
        return value


class OrganizationResponse(BaseModel):
    id: str
    name: str
    role: OrganizationRole
    created_at: datetime


class OrganizationList(BaseModel):
    items: list[OrganizationResponse]
    next_offset: int | None = None
