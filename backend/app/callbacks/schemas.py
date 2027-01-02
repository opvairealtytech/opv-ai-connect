"""Enquiry ingestion and reusable callback execution contracts."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.auth.models import normalize_email, normalize_phone_number

EnquirySource = Literal[
    "website_form",
    "website_chatbot",
    "crm",
    "whatsapp",
    "meta_lead_forms",
    "api",
]
CallbackLifecycleStatus = Literal[
    "enquiry_received",
    "waiting_for_eligible_callback",
    "scheduled",
    "calling",
    "connected",
    "completed",
    "no_answer",
    "failed",
    "human_callback_requested",
    "follow_up_required",
    "blocked",
]
CustomerInterest = Literal[
    "unknown",
    "interested",
    "not_interested",
    "needs_follow_up",
]
LeadQualification = Literal[
    "pending",
    "qualified",
    "unqualified",
    "disqualified",
]
RequiredNextAction = Literal[
    "await_telephony_connection",
    "obtain_consent",
    "call_customer",
    "human_callback",
    "book_appointment",
    "follow_up",
    "none",
]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EnquiryIngestRequest(StrictInput):
    event_id: str = Field(min_length=4, max_length=128)
    source: EnquirySource
    display_name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    phone_number: str | None = Field(default=None, max_length=16)
    company: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=2000)
    agent_id: str | None = None
    consent_verified: bool = False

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

    @field_validator("agent_id")
    @classmethod
    def valid_agent_id(cls, value: str | None) -> str | None:
        return str(UUID(value)) if value is not None else None

    @model_validator(mode="after")
    def require_identity(self) -> Self:
        if self.email is None and self.phone_number is None:
            raise ValueError("Enter an email or phone number.")
        return self


class StructuredConversationOutcome(BaseModel):
    customer_requirements: str = ""
    budget: str | None = None
    preferred_location: str | None = None
    product_preference: str | None = None
    interest_classification: CustomerInterest = "unknown"
    evidence: str = ""
    conversation_summary: str = ""
    follow_up_requested: bool = False
    human_callback_requested: bool = False
    appointment_requested: bool = False


class CallbackTaskResponse(BaseModel):
    id: str
    organization_id: str
    enquiry_id: str
    contact_id: str
    lead_id: str
    agent_id: str | None = None
    source: EnquirySource
    customer_name: str
    customer_email: str | None = None
    customer_phone: str | None = None
    lead_title: str
    lead_stage: str
    outreach_status: Literal["unverified"]
    lifecycle_status: CallbackLifecycleStatus
    blocked_reason: str | None = None
    technical_call_status: str
    customer_interest: CustomerInterest
    lead_qualification: LeadQualification
    required_next_action: RequiredNextAction
    outcome: StructuredConversationOutcome | None = None
    attempt_count: int
    created_at: datetime
    updated_at: datetime


class EnquiryIngestResponse(BaseModel):
    status: Literal["accepted"] = "accepted"
    duplicate: bool = False
    enquiry_id: str
    contact_id: str
    lead_id: str
    callback_task_id: str
    lifecycle_status: CallbackLifecycleStatus
    blocked_reason: str | None = None


class PublicEnquiryResponse(BaseModel):
    status: Literal["accepted"] = "accepted"
    duplicate: bool = False
    enquiry_id: str
    lifecycle_status: CallbackLifecycleStatus


class CallbackDashboardCounts(BaseModel):
    enquiries_received: int
    eligible_tasks: int
    waiting_for_connection: int
    customers_contacted: int
    interested_customers: int
    follow_ups_required: int
    human_callbacks_requested: int
    appointment_requests: int
    failed_callbacks: int


class CallbackDashboardResponse(BaseModel):
    telephony_connected: Literal[False] = False
    counts: CallbackDashboardCounts
    items: list[CallbackTaskResponse]
