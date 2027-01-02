"""Strict contracts for agent drafts, publication and version history."""

import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agents.contracts import PermittedAction

AgentTemplate = Literal[
    "receptionist",
    "sales",
    "customer_support",
    "appointment",
    "instant_callback",
    "followup",
    "website_chatbot",
    "custom",
]
DesiredChannel = Literal[
    "phone",
    "whatsapp",
    "sms",
    "email",
    "website_chat",
]
LeadSourceType = Literal[
    "website_form",
    "website_chatbot",
    "crm",
    "whatsapp",
    "meta_lead_forms",
    "api",
]
AgentStatus = Literal["active", "archived"]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AgentIdentity(StrictInput):
    name: str = Field(min_length=1, max_length=120)
    template: AgentTemplate

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if any(not character.isprintable() for character in value):
            raise ValueError("Agent name must contain printable characters.")
        return value


class AgentCreate(AgentIdentity):
    pass


class CallbackConfig(StrictInput):
    objectives: list[str] = Field(default_factory=list, max_length=12)
    custom_objective: str = Field(default="", max_length=500)
    lead_sources: list[LeadSourceType] = Field(default_factory=list, max_length=6)
    callback_delay_seconds: int = Field(default=60, ge=0, le=86400)
    calling_hours_start: str = Field(default="09:00", max_length=5)
    calling_hours_end: str = Field(default="18:00", max_length=5)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_interval_minutes: int = Field(default=30, ge=5, le=1440)
    human_callback_rules: str = Field(default="", max_length=1000)
    appointment_rules: str = Field(default="", max_length=1000)
    qualification_criteria: str = Field(default="", max_length=1000)

    @field_validator("calling_hours_start", "calling_hours_end")
    @classmethod
    def validate_hhmm(cls, value: str) -> str:
        if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) is None:
            raise ValueError("Use 24-hour HH:MM time format, such as 09:00.")
        return value


class OutboundSalesConfig(StrictInput):
    target_segment: str = Field(default="all_contacts", max_length=120)
    product_to_promote: str = Field(default="", max_length=240)
    qualification_questions: list[str] = Field(default_factory=list, max_length=10)
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_interval_minutes: int = Field(default=60, ge=5, le=1440)
    handover_rules: str = Field(default="", max_length=1000)


class ReceptionistConfig(StrictInput):
    phone_number_label: str = Field(default="", max_length=120)
    departments: list[str] = Field(default_factory=list, max_length=15)
    transfer_rules: str = Field(default="", max_length=1000)
    after_hours_behavior: str = Field(default="collect_callback", max_length=240)


class CustomerSupportConfig(StrictInput):
    common_issues: list[str] = Field(default_factory=list, max_length=15)
    allowed_support_actions: list[str] = Field(default_factory=list, max_length=10)
    escalation_conditions: str = Field(default="", max_length=1000)
    responsible_team: str = Field(default="", max_length=120)


class AppointmentConfig(StrictInput):
    services: list[str] = Field(default_factory=list, max_length=20)
    business_location: str = Field(default="", max_length=240)
    duration_minutes: int = Field(default=30, ge=5, le=480)
    working_days: list[str] = Field(default_factory=list, max_length=7)
    calendar_integration: str = Field(default="not_connected", max_length=80)
    booking_rules: str = Field(default="", max_length=1000)
    reminder_preferences: str = Field(default="none", max_length=240)


class FollowupConfig(StrictInput):
    lead_stages: list[str] = Field(default_factory=list, max_length=5)
    followup_channels: list[DesiredChannel] = Field(default_factory=list, max_length=5)
    interval_hours: int = Field(default=24, ge=1, le=720)
    max_attempts: int = Field(default=3, ge=1, le=10)
    stop_conditions: str = Field(default="opt_out_or_completed", max_length=500)


class WebsiteAssistantConfig(StrictInput):
    authorized_domain: str = Field(default="", max_length=254)
    appearance_title: str = Field(default="Website Assistant", max_length=120)
    info_to_collect: list[str] = Field(default_factory=list, max_length=10)
    qualification_questions: list[str] = Field(default_factory=list, max_length=10)
    callback_behavior: str = Field(default="offer_callback", max_length=240)


class WorkflowConfig(StrictInput):
    business_objective: str = Field(default="", max_length=500)
    trigger: str = Field(default="manual", max_length=120)
    input_sources: list[str] = Field(default_factory=list, max_length=10)
    permitted_actions: list[PermittedAction] = Field(default_factory=list, max_length=8)
    escalation_rules: str = Field(default="", max_length=1000)
    operating_hours_start: str = Field(default="09:00", max_length=5)
    operating_hours_end: str = Field(default="18:00", max_length=5)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    output_requirements: str = Field(default="", max_length=500)
    success_criteria: str = Field(default="", max_length=500)
    paused: bool = False
    outbound_sales: OutboundSalesConfig | None = None
    receptionist: ReceptionistConfig | None = None
    customer_support: CustomerSupportConfig | None = None
    appointment: AppointmentConfig | None = None
    followup: FollowupConfig | None = None
    website_chatbot: WebsiteAssistantConfig | None = None

    @field_validator("operating_hours_start", "operating_hours_end")
    @classmethod
    def validate_operating_hhmm(cls, value: str) -> str:
        if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) is None:
            raise ValueError("Use 24-hour HH:MM time format, such as 09:00.")
        return value


class AgentDraft(AgentIdentity):
    description: str = Field(default="", max_length=1000)
    greeting: str = Field(min_length=1, max_length=500)
    instructions: str = Field(min_length=1, max_length=12000)
    personality: str = Field(default="", max_length=1000)
    languages: list[str] = Field(min_length=1, max_length=10)
    desired_channels: list[DesiredChannel] = Field(default_factory=list, max_length=5)
    knowledge_source_ids: list[str] = Field(default_factory=list, max_length=50)
    callback_config: CallbackConfig | None = None
    workflow_config: WorkflowConfig | None = None

    @field_validator("languages")
    @classmethod
    def validate_languages(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("Languages must be unique.")
        if any(re.fullmatch(r"[a-z]{2,3}(?:-[A-Z]{2})?", v) is None for v in values):
            raise ValueError("Use language codes such as en-IN or te-IN.")
        return values

    @field_validator("desired_channels")
    @classmethod
    def validate_desired_channels(
        cls, values: list[DesiredChannel]
    ) -> list[DesiredChannel]:
        if len(set(values)) != len(values):
            raise ValueError("Desired channels must be unique.")
        return values

    @field_validator("knowledge_source_ids")
    @classmethod
    def validate_knowledge_source_ids(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("Knowledge source IDs must be unique.")
        return [str(UUID(v)) for v in values]


class RevisionRequest(StrictInput):
    revision: int = Field(ge=1, strict=True)


class AgentUpdate(RevisionRequest):
    draft: AgentDraft


class AgentRestore(RevisionRequest):
    version_id: str

    @field_validator("version_id")
    @classmethod
    def validate_version_id(cls, value: str) -> str:
        return str(UUID(value))


class AgentResponse(BaseModel):
    id: str
    organization_id: str
    status: AgentStatus
    draft: AgentDraft
    revision: int
    published_version_id: str | None
    version_number: int
    created_at: datetime
    updated_at: datetime


class AgentList(BaseModel):
    items: list[AgentResponse]
    next_offset: int | None = None


class AgentVersionResponse(BaseModel):
    id: str
    organization_id: str
    agent_id: str
    number: int
    configuration: AgentDraft
    published_at: datetime


class AgentVersionList(BaseModel):
    items: list[AgentVersionResponse]
    next_offset: int | None = None


class TemplateResponse(BaseModel):
    id: AgentTemplate
    name: str
    description: str
    draft: AgentDraft


class AgentReadinessResponse(BaseModel):
    agent_id: str
    template: AgentTemplate
    configuration_saved: bool
    configuration_published: bool
    published_version_number: int
    knowledge_assigned_count: int
    knowledge_ready_count: int
    channels_connected_count: int
    runtime_ready: Literal[False] = False
    lifecycle_state: Literal[
        "draft",
        "published_waiting_runtime",
        "paused",
        "archived",
    ]
    missing_requirements: list[str]


class AgentOperationsMetric(BaseModel):
    label: str
    value: int


class AgentOperationsResponse(BaseModel):
    agent_id: str
    template: AgentTemplate
    runtime_connected: Literal[False] = False
    telephony_connected: Literal[False] = False
    metrics: list[AgentOperationsMetric]
