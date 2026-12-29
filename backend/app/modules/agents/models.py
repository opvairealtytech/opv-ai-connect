from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from app.db.base import InputModel, MongoDocument, MongoObjectId, UTCDateTime


class AgentTemplate(StrEnum):
    RECEPTIONIST = "receptionist"
    SALES = "sales"
    CALLBACK = "instant_callback"
    SUPPORT = "customer_support"
    CHATBOT = "website_chatbot"
    CUSTOM = "custom"


class AgentStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


AgentPurpose = Literal[
    "inbound_reception",
    "outbound_sales",
    "instant_callback",
    "customer_support",
    "website_chat",
    "custom",
]


KnowledgeSelection = dict[
    Annotated[str, Field(pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_/-]{0,127}$")],
    Annotated[str, Field(pattern=r"^[0-9a-f]{24}$")],
]


class AgentConfiguration(InputModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    template: AgentTemplate
    purpose: AgentPurpose
    system_instructions: str = Field(min_length=1, max_length=12000)
    personality: str = Field(default="", max_length=2000)
    behavioral_policies: tuple[str, ...] = Field(default=(), max_length=20)
    language_preferences: tuple[str, ...] = Field(
        default=("en-IN",), min_length=1, max_length=10
    )
    model_profile_ref: str = Field(min_length=1, max_length=128)
    voice_profile_ref: str | None = Field(default=None, max_length=128)
    capabilities: tuple[str, ...] = Field(default=(), max_length=30)
    tool_refs: tuple[str, ...] = Field(default=(), max_length=50)
    knowledge_revisions: KnowledgeSelection = Field(
        default_factory=dict,
        max_length=50,
        description=(
            "V10 source IDs mapped to exact approved revision ObjectIds "
            "within this organization. Exclusive with legacy knowledge_refs."
        ),
    )
    knowledge_refs: tuple[str, ...] = Field(default=(), max_length=50)
    escalation: dict[str, object] = Field(default_factory=dict, max_length=20)
    business_hours: dict[str, object] = Field(default_factory=dict, max_length=50)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    execution_limits: dict[str, int] = Field(default_factory=dict, max_length=20)
    usage_limits: dict[str, int] = Field(default_factory=dict, max_length=20)


class AgentDocument(MongoDocument):
    organization_id: MongoObjectId
    name: str
    normalized_name: str
    description: str
    template: AgentTemplate
    purpose: AgentPurpose
    draft: AgentConfiguration
    revision: int = Field(ge=1)
    status: AgentStatus
    current_version_id: MongoObjectId | None = None
    created_at: UTCDateTime
    updated_at: UTCDateTime
    deleted_at: UTCDateTime | None = None


class AgentVersionDocument(MongoDocument):
    organization_id: MongoObjectId
    agent_id: MongoObjectId
    ordinal: int = Field(ge=1)
    configuration_hash: str
    configuration: AgentConfiguration
    published_at: UTCDateTime
