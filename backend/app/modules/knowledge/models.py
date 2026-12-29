from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ChunkReference(BaseModel):
    origin: str
    title: str | None = None
    heading: str | None = None
    page_or_section: str | None = None
    ordinal: int = Field(ge=0)


class KnowledgeChunk(BaseModel):
    id: str
    organization_id: str
    source_id: str
    revision_id: str
    chunk_ordinal: int = Field(ge=0)
    text: str
    reference: ChunkReference
    embedding: tuple[float, ...] | None = None


class DocumentRevision(BaseModel):
    id: str
    organization_id: str
    source_id: str
    revision: int = Field(ge=1)
    content_hash: str = Field(min_length=64, max_length=64)
    status: Literal["ingested", "duplicate", "rejected"]
    text: str
    origin: str
    title: str | None = None
    extracted_at: datetime
    approved: bool = True


class RetrievalResult(BaseModel):
    chunk: KnowledgeChunk
    score: float
    lexical_score: float = 0
    vector_score: float = 0
    reference: ChunkReference
