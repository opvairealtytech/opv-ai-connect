"""Strict contracts for shared workspace knowledge sources and lexical retrieval."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

KnowledgeSourceType = Literal[
    "website",
    "pdf",
    "docx",
    "text",
    "faq",
    "manual",
]
KnowledgeStatus = Literal[
    "uploaded",
    "processing",
    "ready",
    "failed",
    "ocr_required",
    "unsupported",
]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class KnowledgeTextCreate(StrictInput):
    title: str = Field(min_length=1, max_length=160)
    source_type: Literal["text", "faq", "manual"] = "manual"
    content: str = Field(min_length=1, max_length=100_000)


class KnowledgeUploadCreate(StrictInput):
    title: str = Field(default="", max_length=160)
    filename: str = Field(min_length=1, max_length=160)
    content_base64: str = Field(min_length=1, max_length=7_500_000)


class KnowledgeWebsiteCreate(StrictInput):
    title: str = Field(min_length=1, max_length=160)
    url: str = Field(min_length=8, max_length=512)
    max_pages: int = Field(default=5, ge=1, le=10)
    max_depth: int = Field(default=1, ge=0, le=2)


class KnowledgeAssignRequest(StrictInput):
    agent_ids: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("agent_ids")
    @classmethod
    def validate_agent_ids(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("Agent IDs must be unique.")
        return [str(UUID(v)) for v in values]


class KnowledgeRetrieveRequest(StrictInput):
    query: str = Field(min_length=1, max_length=500)
    agent_id: str | None = None
    limit: int = Field(default=5, ge=1, le=20)

    @field_validator("agent_id")
    @classmethod
    def validate_agent_id(cls, value: str | None) -> str | None:
        return str(UUID(value)) if value is not None else None


class KnowledgeSourceResponse(BaseModel):
    id: str
    organization_id: str
    title: str
    source_type: KnowledgeSourceType
    status: KnowledgeStatus
    error_detail: str | None = None
    source_url: str | None = None
    filename: str | None = None
    content_hash: str
    page_count: int
    chunk_count: int
    assigned_agent_ids: list[str]
    created_at: datetime
    updated_at: datetime


class KnowledgeSourceList(BaseModel):
    items: list[KnowledgeSourceResponse]
    next_offset: int | None = None


class KnowledgeChunkResponse(BaseModel):
    id: str
    source_id: str
    chunk_index: int
    page_number: int | None = None
    source_url: str | None = None
    text: str


class KnowledgeRetrievalHit(BaseModel):
    chunk_id: str
    source_id: str
    source_title: str
    source_type: KnowledgeSourceType
    page_number: int | None = None
    source_url: str | None = None
    score: float
    untrusted_content: str


class KnowledgeRetrieveResponse(BaseModel):
    retrieval_mode: Literal["lexical"] = "lexical"
    semantic_embeddings_configured: Literal[False] = False
    hits: list[KnowledgeRetrievalHit]
