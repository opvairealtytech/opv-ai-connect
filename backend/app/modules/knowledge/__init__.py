"""Secure, provider-independent knowledge ingestion foundations."""

from .chunking import ChunkingConfig, chunk_document
from .contracts import (
    DocumentMetadata,
    ExtractionStatus,
    NormalizedDocument,
    SourceIdentity,
    SourceType,
)
from .embeddings import DeterministicOfflineEmbedding
from .extractors import extract_document
from .limits import ResourceLimits
from .models import DocumentRevision, KnowledgeChunk, RetrievalResult
from .retrieval import hybrid_search
from .service import KnowledgeIngestionService
from .storage import KnowledgeStore

__all__ = [
    "DocumentMetadata",
    "ExtractionStatus",
    "NormalizedDocument",
    "SourceIdentity",
    "SourceType",
    "extract_document",
    "ResourceLimits",
    "ChunkingConfig",
    "chunk_document",
    "DeterministicOfflineEmbedding",
    "DocumentRevision",
    "KnowledgeChunk",
    "RetrievalResult",
    "hybrid_search",
    "KnowledgeIngestionService",
    "KnowledgeStore",
]
