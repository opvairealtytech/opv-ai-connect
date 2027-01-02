"""Shared Knowledge Engine service: ingestion, assignment, and retrieval."""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from app.agents.repository import AgentRepository
from app.database import MongoDatabase, utc_now
from app.knowledge.repository import KnowledgeRepository
from app.knowledge.schemas import (
    KnowledgeChunkResponse,
    KnowledgeRetrievalHit,
    KnowledgeRetrieveRequest,
    KnowledgeRetrieveResponse,
    KnowledgeSourceList,
    KnowledgeSourceResponse,
    KnowledgeTextCreate,
    KnowledgeWebsiteCreate,
)
from app.knowledge.security import (
    DocumentExtractionError,
    ExtractedSegment,
    UnsafeUrlError,
    chunk_segments,
    crawl_website,
    extract_document_segments,
    normalize_text,
    sanitize_filename,
)
from app.organizations.service import OrganizationContext


def _source_response(row: dict[str, Any]) -> KnowledgeSourceResponse:
    return KnowledgeSourceResponse.model_validate({**row, "id": row["_id"]})


class KnowledgeService:
    def __init__(
        self,
        database: MongoDatabase,
        repo: KnowledgeRepository,
        agent_repo: AgentRepository,
    ) -> None:
        self.database = database
        self.repo = repo
        self.agent_repo = agent_repo

    @staticmethod
    def _require_write(context: OrganizationContext) -> None:
        if context.role not in ("owner", "admin"):
            raise HTTPException(403, "Knowledge management permission required.")

    async def list_sources(
        self,
        context: OrganizationContext,
        *,
        offset: int = 0,
        limit: int = 25,
        agent_id: str | None = None,
    ) -> KnowledgeSourceList:
        rows = await self.repo.list_sources(
            context, offset=offset, limit=limit + 1, agent_id=agent_id
        )
        return KnowledgeSourceList(
            items=[_source_response(r) for r in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    async def list_chunks(
        self, context: OrganizationContext, source_id: str
    ) -> list[KnowledgeChunkResponse]:
        source = await self.repo.get_source(context, source_id)
        if source is None:
            raise HTTPException(404, "Knowledge source not found.")
        rows = await self.repo.list_chunks(context, source_id)
        return [
            KnowledgeChunkResponse(
                id=str(r["_id"]),
                source_id=str(r["source_id"]),
                chunk_index=int(r["chunk_index"]),
                page_number=r.get("page_number"),
                source_url=r.get("source_url"),
                text=str(r["text"]),
            )
            for r in rows
        ]

    async def _store_processed_source(
        self,
        *,
        context: OrganizationContext,
        source_id: str,
        title: str,
        source_type: str,
        status: str,
        error_detail: str | None,
        source_url: str | None,
        filename: str | None,
        raw_content: str | None,
        content_hash: str,
        page_count: int,
        segments: list[ExtractedSegment],
    ) -> KnowledgeSourceResponse:
        now = utc_now()
        chunks = chunk_segments(segments) if status == "ready" else []
        chunk_docs = [
            {
                "_id": str(uuid4()),
                "organization_id": context.organization_id,
                "source_id": source_id,
                "chunk_index": idx,
                "page_number": seg.page_number,
                "source_url": seg.source_url,
                "text": seg.text,
                "text_lower": seg.text.lower(),
                "created_at": now,
            }
            for idx, seg in enumerate(chunks)
        ]
        source_doc: dict[str, Any] = {
            "_id": source_id,
            "organization_id": context.organization_id,
            "created_by": context.actor_user_id,
            "title": title,
            "source_type": source_type,
            "status": status,
            "error_detail": error_detail,
            "source_url": source_url,
            "filename": filename,
            "content_hash": content_hash,
            "raw_content": raw_content,
            "page_count": page_count,
            "chunk_count": len(chunk_docs),
            "assigned_agent_ids": [],
            "created_at": now,
            "updated_at": now,
        }
        async with self.database.transaction() as tx:
            await self.repo.insert_source(source_doc, session=tx)
            if chunk_docs:
                await self.repo.replace_chunks(
                    context, source_id, chunk_docs, session=tx
                )
        return _source_response(source_doc)

    async def create_text_source(
        self, context: OrganizationContext, payload: KnowledgeTextCreate
    ) -> KnowledgeSourceResponse:
        self._require_write(context)
        normalized = normalize_text(payload.content)
        if not normalized:
            raise HTTPException(422, "Knowledge content cannot be empty.")
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        return await self._store_processed_source(
            context=context,
            source_id=str(uuid4()),
            title=payload.title,
            source_type=payload.source_type,
            status="ready",
            error_detail=None,
            source_url=None,
            filename=None,
            raw_content=normalized,
            content_hash=digest,
            page_count=1,
            segments=[ExtractedSegment(text=normalized)],
        )

    async def create_website_source(
        self,
        context: OrganizationContext,
        payload: KnowledgeWebsiteCreate,
        *,
        fetcher: object | None = None,
    ) -> KnowledgeSourceResponse:
        self._require_write(context)
        try:
            segments = crawl_website(
                payload.url,
                max_pages=payload.max_pages,
                max_depth=payload.max_depth,
                fetcher=fetcher,
            )
        except UnsafeUrlError as exc:
            raise HTTPException(422, str(exc)) from exc

        combined = "\n\n".join(seg.text for seg in segments)
        digest = hashlib.sha256(combined.encode("utf-8")).hexdigest()
        return await self._store_processed_source(
            context=context,
            source_id=str(uuid4()),
            title=payload.title,
            source_type="website",
            status="ready",
            error_detail=None,
            source_url=payload.url,
            filename=None,
            raw_content=combined[:100_000],
            content_hash=digest,
            page_count=len(segments),
            segments=segments,
        )

    async def upload_document(
        self,
        context: OrganizationContext,
        *,
        title: str,
        filename: str,
        content_bytes: bytes,
    ) -> KnowledgeSourceResponse:
        self._require_write(context)
        safe_name = sanitize_filename(filename)
        digest = hashlib.sha256(content_bytes).hexdigest()
        try:
            source_type, segments = extract_document_segments(
                filename=safe_name, content_bytes=content_bytes
            )
        except DocumentExtractionError as exc:
            if exc.status in ("ocr_required", "unsupported"):
                ext_type = (
                    "pdf"
                    if safe_name.lower().endswith(".pdf")
                    else "docx"
                    if safe_name.lower().endswith(".docx")
                    else "text"
                )
                return await self._store_processed_source(
                    context=context,
                    source_id=str(uuid4()),
                    title=title.strip() or safe_name,
                    source_type=ext_type,
                    status=exc.status,
                    error_detail=str(exc),
                    source_url=None,
                    filename=safe_name,
                    raw_content=None,
                    content_hash=digest,
                    page_count=0,
                    segments=[],
                )
            raise HTTPException(422, str(exc)) from exc

        combined = "\n\n".join(seg.text for seg in segments)
        return await self._store_processed_source(
            context=context,
            source_id=str(uuid4()),
            title=title.strip() or safe_name,
            source_type=source_type,
            status="ready",
            error_detail=None,
            source_url=None,
            filename=safe_name,
            raw_content=combined[:100_000],
            content_hash=digest,
            page_count=len({s.page_number for s in segments if s.page_number}) or 1,
            segments=segments,
        )

    async def reprocess_source(
        self,
        context: OrganizationContext,
        source_id: str,
        *,
        fetcher: object | None = None,
    ) -> KnowledgeSourceResponse:
        self._require_write(context)
        source = await self.repo.get_source(context, source_id)
        if source is None:
            raise HTTPException(404, "Knowledge source not found.")

        source_type = str(source["source_type"])
        segments: list[ExtractedSegment] = []
        if source_type == "website" and source.get("source_url"):
            try:
                segments = crawl_website(str(source["source_url"]), fetcher=fetcher)
            except UnsafeUrlError as exc:
                updated = await self.repo.update_source(
                    context,
                    source_id,
                    {
                        "status": "failed",
                        "error_detail": str(exc),
                        "updated_at": utc_now(),
                    },
                )
                assert updated is not None
                return _source_response(updated)
        elif source.get("raw_content"):
            segments = [ExtractedSegment(text=str(source["raw_content"]))]
        else:
            raise HTTPException(
                422,
                "This source cannot be reprocessed without re-uploading the file.",
            )

        now = utc_now()
        chunks = chunk_segments(segments)
        chunk_docs = [
            {
                "_id": str(uuid4()),
                "organization_id": context.organization_id,
                "source_id": source_id,
                "chunk_index": idx,
                "page_number": seg.page_number,
                "source_url": seg.source_url,
                "text": seg.text,
                "text_lower": seg.text.lower(),
                "created_at": now,
            }
            for idx, seg in enumerate(chunks)
        ]
        async with self.database.transaction() as tx:
            await self.repo.replace_chunks(context, source_id, chunk_docs, session=tx)
            updated = await self.repo.update_source(
                context,
                source_id,
                {
                    "status": "ready",
                    "error_detail": None,
                    "chunk_count": len(chunk_docs),
                    "updated_at": now,
                },
                session=tx,
            )
        assert updated is not None
        return _source_response(updated)

    async def assign_agents(
        self,
        context: OrganizationContext,
        source_id: str,
        agent_ids: list[str],
    ) -> KnowledgeSourceResponse:
        self._require_write(context)
        source = await self.repo.get_source(context, source_id)
        if source is None:
            raise HTTPException(404, "Knowledge source not found.")
        for aid in agent_ids:
            if await self.agent_repo.get(context, aid) is None:
                raise HTTPException(
                    404, "Assigned AI employee was not found in this workspace."
                )
        updated = await self.repo.update_source(
            context,
            source_id,
            {"assigned_agent_ids": agent_ids, "updated_at": utc_now()},
        )
        assert updated is not None
        return _source_response(updated)

    async def delete_source(self, context: OrganizationContext, source_id: str) -> None:
        self._require_write(context)
        async with self.database.transaction() as tx:
            deleted = await self.repo.delete_source(context, source_id, session=tx)
        if not deleted:
            raise HTTPException(404, "Knowledge source not found.")

    async def retrieve(
        self, context: OrganizationContext, payload: KnowledgeRetrieveRequest
    ) -> KnowledgeRetrieveResponse:
        hits = await self.repo.lexical_search(
            context,
            query=payload.query,
            agent_id=payload.agent_id,
            limit=payload.limit,
        )
        return KnowledgeRetrieveResponse(
            hits=[
                KnowledgeRetrievalHit(
                    chunk_id=str(chunk["_id"]),
                    source_id=str(chunk["source_id"]),
                    source_title=str(src["title"]),
                    source_type=src["source_type"],
                    page_number=chunk.get("page_number"),
                    source_url=chunk.get("source_url"),
                    score=score,
                    untrusted_content=str(chunk["text"]),
                )
                for score, chunk, src in hits
            ]
        )
