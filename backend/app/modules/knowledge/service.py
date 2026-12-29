from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from .chunking import ChunkingConfig, chunk_document
from .embeddings import EmbeddingProvider, validate_embeddings
from .models import DocumentRevision, KnowledgeChunk
from .storage import KnowledgeStore


class KnowledgeIngestionService:
    def __init__(
        self,
        store: KnowledgeStore,
        embeddings: EmbeddingProvider,
        *,
        chunking: ChunkingConfig | None = None,
        batch_size: int = 32,
    ) -> None:
        if batch_size < 1 or batch_size > 256:
            raise ValueError("invalid embedding batch size")
        self.store = store
        self.embeddings = embeddings
        self.chunking = chunking or ChunkingConfig()
        self.batch_size = batch_size

    async def ingest(
        self,
        *,
        organization_id: str,
        source_id: str,
        revision_id: str,
        revision: int,
        content_hash: str,
        text: str,
        origin: str,
        title: str | None,
        extracted_at: datetime,
        approved: bool = True,
    ) -> tuple[DocumentRevision, bool]:
        if not text.strip():
            raise ValueError("empty document")
        chunks = chunk_document(
            organization_id=organization_id,
            source_id=source_id,
            revision_id=revision_id,
            text=text,
            origin=origin,
            title=title,
            config=self.chunking,
        )
        embedded: list[KnowledgeChunk] = []
        for offset in range(0, len(chunks), self.batch_size):
            batch = chunks[offset : offset + self.batch_size]
            vectors = await self.embeddings.embed(
                [chunk.text for chunk in batch],
                timeout_seconds=30,
            )
            validated = validate_embeddings(
                vectors,
                expected_count=len(batch),
                dimensions=self.embeddings.dimensions,
            )
            embedded.extend(
                chunk.model_copy(update={"embedding": vector})
                for chunk, vector in zip(batch, validated, strict=True)
            )
        document = DocumentRevision(
            id=revision_id,
            organization_id=organization_id,
            source_id=source_id,
            revision=revision,
            content_hash=content_hash,
            status="ingested",
            text=text,
            origin=origin,
            title=title,
            extracted_at=extracted_at,
            approved=approved,
        )
        return await self.store.ingest_revision(document, embedded)

    async def retrieve(
        self,
        *,
        query: str,
        organization_id: str,
        source_ids: Sequence[str] | None = None,
        limit: int = 10,
    ) -> tuple[object, ...]:
        from .retrieval import hybrid_search

        chunks = await self.store.chunks(
            organization_id,
            source_ids,
            approved_only=True,
        )
        if not chunks:
            return ()
        vectors = await self.embeddings.embed([query], timeout_seconds=30)
        validated = validate_embeddings(
            vectors,
            expected_count=1,
            dimensions=self.embeddings.dimensions,
        )
        approved = (
            set(source_ids)
            if source_ids is not None
            else {chunk.source_id for chunk in chunks}
        )
        return await hybrid_search(
            query=query,
            chunks=chunks,
            query_embedding=validated[0],
            organization_id=organization_id,
            approved_source_ids=approved,
            limit=limit,
        )
