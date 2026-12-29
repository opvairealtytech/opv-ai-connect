from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class SourceType(StrEnum):
    WEBSITE_PAGE = "website_page"
    WEBSITE_CRAWL = "website_crawl"
    PDF = "pdf"
    DOCX = "docx"
    TEXT = "text"
    MARKDOWN = "markdown"
    MANUAL = "manual"
    FAQ = "faq"


class ExtractionStatus(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    OCR_REQUIRED = "ocr_required"
    UNSUPPORTED = "unsupported"
    REJECTED = "rejected"
    ERROR = "error"


class SourceIdentity(BaseModel):
    organization_id: str = Field(min_length=1, max_length=128)
    source_id: str = Field(min_length=1, max_length=128)
    source_type: SourceType


class DocumentMetadata(BaseModel):
    organization_id: str = Field(min_length=1, max_length=128)
    source_id: str = Field(min_length=1, max_length=128)
    source_type: SourceType
    origin: str = Field(min_length=1, max_length=2048)
    content_hash: str = Field(min_length=64, max_length=64)
    status: ExtractionStatus
    title: str | None = Field(default=None, max_length=512)
    page_or_section: str | None = Field(default=None, max_length=256)
    extracted_at: datetime
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class NormalizedDocument(BaseModel):
    metadata: DocumentMetadata
    text: str
    sections: tuple[str, ...] = ()


class FAQItem(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    answer: str = Field(min_length=1, max_length=10000)


def content_hash(text: str) -> str:
    import hashlib

    normalized = "\n".join(text.strip().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
