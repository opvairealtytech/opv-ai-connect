"""Reusable structured event and action contracts for future agent collaboration."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

AgentEventType = Literal[
    "enquiry.received",
    "lead.qualified",
    "customer.callback_requested",
    "appointment.requested",
    "appointment.confirmed",
    "support.escalated",
    "followup.required",
]

PermittedAction = Literal[
    "read_authorized_knowledge",
    "find_customer",
    "create_or_update_lead",
    "request_human_callback",
    "request_appointment",
    "schedule_followup",
    "request_authorized_message_delivery",
    "request_authorized_agent_handover",
]


class AgentEventContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=4, max_length=128)
    event_type: AgentEventType
    organization_id: UUID
    agent_id: UUID
    published_version_id: UUID
    contact_id: UUID | None = None
    lead_id: UUID | None = None
    occurred_at: datetime


class AgentActionContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: PermittedAction
    organization_id: UUID
    agent_id: UUID
    published_version_id: UUID
    idempotency_key: str = Field(min_length=4, max_length=128)
    consent_verified: bool = False
    requires_runtime: Literal[True] = True
