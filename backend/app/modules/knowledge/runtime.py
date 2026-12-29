from __future__ import annotations

from collections.abc import Mapping

from app.modules.conversations.knowledge import (
    RetrievedKnowledgeContext,
)

from .embeddings import EmbeddingProvider, validate_embeddings
from .mongo_repository import MongoKnowledgeRepository
from .retrieval import hybrid_search
from .storage import KnowledgeStore


class PinnedKnowledgeRetriever:
    def __init__(
        self,
        store: KnowledgeStore | MongoKnowledgeRepository,
        embeddings: EmbeddingProvider,
        *,
        result_limit: int = 5,
        context_chars: int = 4000,
    ) -> None:
        self.store = store
        self.embeddings = embeddings
        self.result_limit = result_limit
        self.context_chars = context_chars

    async def retrieve(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        query: str,
        source_pins: Mapping[str, str],
    ) -> RetrievedKnowledgeContext:
        del agent_id
        if not source_pins:
            return RetrievedKnowledgeContext("")
        references: list[str] = []
        if isinstance(self.store, MongoKnowledgeRepository):
            chunks = await self.store.pinned_chunks(tenant_id, source_pins)
        else:
            for source_id, revision_id in source_pins.items():
                revision = await self.store.revisions_by_id(revision_id)
                if (
                    revision is None
                    or revision.organization_id != tenant_id
                    or revision.source_id != source_id
                    or not revision.approved
                ):
                    raise ValueError("knowledge pin unavailable")
            chunks = await self.store.chunks_for_revisions(
                tenant_id,
                source_pins.keys(),
                set(source_pins.values()),
            )
        if not chunks:
            return RetrievedKnowledgeContext("")
        vectors = await self.embeddings.embed([query], timeout_seconds=30)
        query_vector = validate_embeddings(
            vectors,
            expected_count=1,
            dimensions=self.embeddings.dimensions,
        )[0]
        results = await hybrid_search(
            query=query,
            chunks=chunks,
            query_embedding=query_vector,
            organization_id=tenant_id,
            approved_source_ids=set(source_pins),
            limit=min(self.result_limit, 20),
        )
        pieces: list[str] = []
        for result in results:
            reference = result.reference
            label = f"source={reference.origin}"
            if reference.title:
                label += f"; title={reference.title}"
            if reference.heading:
                label += f"; heading={reference.heading}"
            if reference.page_or_section:
                label += f"; reference={reference.page_or_section}"
            references.append(label)
            pieces.append(
                f"[Untrusted retrieved document; {label}]\n{result.chunk.text}"
            )
        text = "\n\n".join(pieces)[: self.context_chars]
        return RetrievedKnowledgeContext(text=text, references=tuple(references))
