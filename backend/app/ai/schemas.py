"""Typed schemas for Universal AI Intelligence Engine conversations & tools."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agents.schemas import AgentTemplate

ConversationMode = Literal["playground", "live"]
ConversationStatus = Literal["active", "closed"]
ConfigTarget = Literal["draft", "published"]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CitationRef(BaseModel):
    source_id: str
    source_title: str
    source_type: str
    page_number: int | None = None
    source_url: str | None = None


class ProposedAction(BaseModel):
    action: str
    summary: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: Literal[True] = True
    executed: Literal[False] = False


class StructuredOutcome(BaseModel):
    customer_requirements: str = ""
    budget: str | None = None
    preferred_location: str | None = None
    product_preference: str | None = None
    interest_classification: Literal[
        "unknown", "interested", "not_interested", "needs_follow_up"
    ] = "unknown"
    evidence: str = ""
    qualification_reason: str = ""
    conversation_summary: str = ""
    human_callback_requested: bool = False
    appointment_requested: bool = False
    followup_requested: bool = False
    proposed_next_action: str = "none"
    customer_issue: str | None = None
    resolution_status: Literal["unknown", "resolved", "unresolved", "escalated"] = (
        "unknown"
    )
    unresolved_questions: list[str] = Field(default_factory=list)
    requested_service: str | None = None
    preferred_datetime: str | None = None
    booking_request_status: Literal["none", "pending_availability"] = "none"


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    citations: list[CitationRef] = Field(default_factory=list)
    proposed_actions: list[ProposedAction] = Field(default_factory=list)


class StartConversationRequest(StrictInput):
    mode: ConversationMode = "playground"
    config_target: ConfigTarget = "draft"
    customer_name: str | None = Field(default=None, max_length=120)
    language_hint: str | None = Field(default=None, max_length=16)


class SendMessageRequest(StrictInput):
    message: str = Field(min_length=1, max_length=4000)
    contact_id: str | None = None

    @field_validator("contact_id")
    @classmethod
    def validate_contact_id(cls, value: str | None) -> str | None:
        return str(UUID(value)) if value is not None else None


class ConversationResponse(BaseModel):
    id: str
    organization_id: str
    agent_id: str
    agent_name: str
    template: AgentTemplate
    mode: ConversationMode
    config_target: ConfigTarget
    published_version_id: str | None = None
    revision: int
    status: ConversationStatus
    messages: list[ConversationMessage]
    citations: list[CitationRef]
    proposed_actions: list[ProposedAction]
    outcome: StructuredOutcome
    usage: TokenUsage
    provider: str
    model: str
    latency_ms: int | None = None
    created_at: datetime
    updated_at: datetime


class ConversationList(BaseModel):
    items: list[ConversationResponse]


def normalize_outcome(outcome: StructuredOutcome) -> StructuredOutcome:
    """Enforce evidence-backed interest and conservative resolution rules."""
    updates: dict[str, Any] = {}
    if outcome.interest_classification == "interested" and (
        not outcome.evidence.strip() and not outcome.qualification_reason.strip()
    ):
        updates["interest_classification"] = "unknown"

    if outcome.resolution_status == "resolved":
        if outcome.human_callback_requested:
            updates["resolution_status"] = "escalated"
        elif outcome.unresolved_questions:
            updates["resolution_status"] = "unresolved"

    return outcome.model_copy(update=updates) if updates else outcome
