from __future__ import annotations

import asyncio
from collections.abc import Iterable

from .models import DocumentRevision, KnowledgeChunk


class KnowledgeStore:
    def __init__(self) -> None:
        self._revisions: dict[tuple[str, str], DocumentRevision] = {}
        self._chunks: dict[str, KnowledgeChunk] = {}
        self._hashes: dict[tuple[str, str], str] = {}
        self._lock = asyncio.Lock()

    async def ingest_revision(
        self,
        revision: DocumentRevision,
        chunks: Iterable[KnowledgeChunk],
    ) -> tuple[DocumentRevision, bool]:
        async with self._lock:
            key = (revision.organization_id, revision.source_id)
            existing = self._revisions.get(key)
            if existing and existing.content_hash == revision.content_hash:
                return existing, True
            if existing and revision.revision <= existing.revision:
                raise ValueError("revision must increase")
            if existing and (revision.organization_id, revision.source_id) != (
                existing.organization_id,
                existing.source_id,
            ):
                raise ValueError("source identity mismatch")
            previous_chunks = [
                chunk
                for chunk in self._chunks.values()
                if chunk.organization_id == revision.organization_id
                and chunk.source_id == revision.source_id
            ]
            for chunk in previous_chunks:
                del self._chunks[chunk.id]
            self._revisions[key] = revision
            self._hashes[(revision.organization_id, revision.content_hash)] = (
                revision.id
            )
            for chunk in chunks:
                if (
                    chunk.organization_id != revision.organization_id
                    or chunk.source_id != revision.source_id
                    or chunk.revision_id != revision.id
                ):
                    raise ValueError("chunk boundary mismatch")
                self._chunks[chunk.id] = chunk
            return revision, False

    async def revisions(
        self,
        organization_id: str,
        source_id: str | None = None,
    ) -> tuple[DocumentRevision, ...]:
        async with self._lock:
            values = [
                revision
                for (org, source), revision in self._revisions.items()
                if org == organization_id and (source_id is None or source == source_id)
            ]
            return tuple(values)

    async def chunks(
        self,
        organization_id: str,
        source_ids: Iterable[str] | None = None,
        approved_only: bool = True,
    ) -> tuple[KnowledgeChunk, ...]:
        allowed = set(source_ids) if source_ids is not None else None
        async with self._lock:
            approved_sources = {
                key[1]
                for key, revision in self._revisions.items()
                if key[0] == organization_id
                and (not approved_only or revision.approved)
            }
            values = [
                chunk
                for chunk in self._chunks.values()
                if chunk.organization_id == organization_id
                and chunk.source_id in approved_sources
                and (allowed is None or chunk.source_id in allowed)
            ]
            return tuple(values)

    async def revisions_by_id(self, revision_id: str) -> DocumentRevision | None:
        async with self._lock:
            return next(
                (
                    revision
                    for revision in self._revisions.values()
                    if revision.id == revision_id
                ),
                None,
            )

    async def revoke_revision(self, revision_id: str) -> bool:
        async with self._lock:
            for key, revision in self._revisions.items():
                if revision.id == revision_id:
                    self._revisions[key] = revision.model_copy(
                        update={"approved": False}
                    )
                    return True
            return False

    async def chunks_for_revisions(
        self,
        organization_id: str,
        source_ids: Iterable[str],
        revision_ids: set[str],
    ) -> tuple[KnowledgeChunk, ...]:
        allowed = set(source_ids)
        async with self._lock:
            return tuple(
                chunk
                for chunk in self._chunks.values()
                if chunk.organization_id == organization_id
                and chunk.source_id in allowed
                and chunk.revision_id in revision_ids
            )
