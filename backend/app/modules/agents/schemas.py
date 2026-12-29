from __future__ import annotations

import re
from typing import Any

from pydantic import Field, model_validator

from app.db.base import InputModel, MongoObjectId, UTCDateTime
from app.modules.agents.models import (
    AgentConfiguration,
    AgentDocument,
    AgentPurpose,
    AgentStatus,
    AgentTemplate,
    AgentVersionDocument,
    KnowledgeSelection,
)

_CREDENTIAL_MARKERS = (
    "password",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "bearer ",
)


class AgentCreate(InputModel):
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
    escalation: dict[str, Any] = Field(default_factory=dict, max_length=20)
    business_hours: dict[str, Any] = Field(default_factory=dict, max_length=50)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    execution_limits: dict[str, int] = Field(default_factory=dict, max_length=20)
    usage_limits: dict[str, int] = Field(default_factory=dict, max_length=20)

    @model_validator(mode="after")
    def reject_sensitive_or_executable_configuration(self) -> AgentCreate:
        if self.knowledge_revisions and self.knowledge_refs:
            raise ValueError("Cannot combine persistent and legacy knowledge")
        serialized = self.model_dump_json().lower()
        if any(marker in serialized for marker in _CREDENTIAL_MARKERS):
            raise ValueError("Credentials and secrets are not allowed")
        if re.search(
            r"<script|javascript:|```(?:bash|sh|python)|exec\(|eval\(", serialized
        ):
            raise ValueError("Executable or unsafe configuration is not allowed")
        return self


class AgentUpdate(InputModel):
    revision: int = Field(ge=1)
    data: AgentCreate


class AgentResponse(InputModel):
    id: MongoObjectId
    organization_id: MongoObjectId
    name: str
    description: str
    template: AgentTemplate
    purpose: str
    draft: AgentConfiguration
    revision: int
    status: AgentStatus
    current_version_id: MongoObjectId | None
    created_at: UTCDateTime
    updated_at: UTCDateTime

    @classmethod
    def from_document(cls, document: AgentDocument) -> AgentResponse:
        return cls.model_validate(document, from_attributes=True)


class AgentVersionResponse(InputModel):
    id: MongoObjectId
    organization_id: MongoObjectId
    agent_id: MongoObjectId
    ordinal: int
    configuration_hash: str
    configuration: AgentConfiguration
    published_at: UTCDateTime

    @classmethod
    def from_document(cls, document: AgentVersionDocument) -> AgentVersionResponse:
        return cls.model_validate(document, from_attributes=True)
