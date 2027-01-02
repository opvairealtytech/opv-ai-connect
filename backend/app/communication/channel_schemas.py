"""Workspace-scoped communication channel connection and readiness contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ChannelProductType = Literal["whatsapp", "sms", "email", "telephony"]
ChannelOwnership = Literal["customer_owned", "platform_managed"]
ChannelConnectionStatus = Literal["pending_verification", "not_connected"]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ChannelConnectionCreate(StrictInput):
    channel_type: ChannelProductType
    display_name: str = Field(min_length=1, max_length=120)
    identifier: str = Field(min_length=2, max_length=160)
    ownership: ChannelOwnership = "customer_owned"
    capabilities: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("display_name", "identifier")
    @classmethod
    def check_printable(cls, value: str) -> str:
        if any(not ch.isprintable() for ch in value):
            raise ValueError("Value must contain printable characters.")
        return value


class ChannelConnectionResponse(BaseModel):
    id: str
    organization_id: str
    channel_type: ChannelProductType
    display_name: str
    identifier: str
    ownership: ChannelOwnership
    status: ChannelConnectionStatus
    capabilities: list[str]
    created_at: datetime
    updated_at: datetime


class ChannelConnectionList(BaseModel):
    items: list[ChannelConnectionResponse]


class ProductReadinessItem(BaseModel):
    channel_type: ChannelProductType
    connected_count: int
    pending_count: int
    live_delivery_available: Literal[False] = False
    status_label: str


class WorkspaceReadinessResponse(BaseModel):
    auth_otp_isolated: Literal[True] = True
    products: list[ProductReadinessItem]
    customers_count: int
    leads_count: int
    ai_employees_count: int
    knowledge_sources_count: int
    enquiries_count: int
