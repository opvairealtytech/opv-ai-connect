from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence

from bson import ObjectId
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, OperationFailure

from .models import DocumentRevision, KnowledgeChunk


class MongoKnowledgeRepository:
    def __init__(
        self,
        database: AsyncDatabase[dict[str, object]],
        *,
        timeout_seconds: float = 30,
        max_retries: int = 3,
    ) -> None:
        if timeout_seconds <= 0 or max_retries < 1:
            raise ValueError("invalid repository retry limits")
        self.database = database
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    async def ingest(
        self,
        revision: DocumentRevision,
        chunks: Sequence[KnowledgeChunk],
    ) -> tuple[DocumentRevision, bool]:
        for attempt in range(self.max_retries):
            try:
                return await asyncio.wait_for(
                    self._ingest_once(revision, chunks),
                    timeout=self.timeout_seconds,
                )
            except OperationFailure as exc:
                if not exc.has_error_label("TransientTransactionError"):
                    raise
                if attempt == self.max_retries - 1:
                    raise
            except TimeoutError:
                if attempt == self.max_retries - 1:
                    raise
        raise RuntimeError("unreachable")

    async def _ingest_once(
        self,
        revision: DocumentRevision,
        chunks: Sequence[KnowledgeChunk],
    ) -> tuple[DocumentRevision, bool]:
        revision_id = ObjectId(revision.id)
        revisions = self.database["knowledge_revisions"]
        async with self.database.client.start_session() as session:
            await session.start_transaction()
            try:
                existing = await revisions.find_one(
                    {
                        "organization_id": revision.organization_id,
                        "source_id": revision.source_id,
                        "content_hash": revision.content_hash,
                    },
                    session=session,
                )
                if existing is not None:
                    await session.abort_transaction()
                    return revision, True
                source = {
                    "_id": ObjectId(),
                    "organization_id": revision.organization_id,
                    "source_id": revision.source_id,
                    "approved": revision.approved,
                    "created_at": revision.extracted_at,
                }
                await self.database["knowledge_sources"].update_one(
                    {
                        "organization_id": revision.organization_id,
                        "source_id": revision.source_id,
                    },
                    {"$setOnInsert": source},
                    upsert=True,
                    session=session,
                )
                revision_document = revision.model_dump(mode="json")
                revision_document["_id"] = revision_id
                revision_document["public_id"] = revision.id
                revision_document["created_at"] = revision.extracted_at
                try:
                    await revisions.insert_one(revision_document, session=session)
                except DuplicateKeyError:
                    await session.abort_transaction()
                    return revision, True
                chunk_documents: list[dict[str, object]] = []
                for chunk in chunks:
                    if (
                        chunk.organization_id != revision.organization_id
                        or chunk.source_id != revision.source_id
                        or chunk.revision_id != revision.id
                    ):
                        raise ValueError("chunk boundary mismatch")
                    document = chunk.model_dump(mode="json")
                    document["_id"] = ObjectId()
                    document["public_id"] = chunk.id
                    document["revision_id"] = revision_id
                    document["ordinal"] = chunk.chunk_ordinal
                    document["created_at"] = revision.extracted_at
                    chunk_documents.append(document)
                if chunk_documents:
                    await self.database["knowledge_chunks"].insert_many(
                        chunk_documents, session=session
                    )
                await session.commit_transaction()
                return revision, False
            except Exception:
                await session.abort_transaction()
                raise

    async def set_approval(
        self,
        organization_id: str,
        source_id: str,
        approved: bool,
        *,
        revision_id: str | None = None,
    ) -> None:
        """Trusted management operation. Omit revision_id for source withdrawal."""
        scope: dict[str, object] = {
            "organization_id": organization_id,
            "source_id": source_id,
        }
        collection = "knowledge_sources"
        if revision_id is not None:
            scope["_id"] = ObjectId(revision_id)
            collection = "knowledge_revisions"
        result = await self.database[collection].update_one(
            scope, {"$set": {"approved": approved}}
        )
        if not result.matched_count:
            raise ValueError("Knowledge unavailable")

    async def eligible(
        self,
        org: str,
        pins: Mapping[str, str],
        session: AsyncClientSession | None = None,
    ) -> bool:
        sources = {
            "organization_id": org,
            "approved": True,
            "source_id": {"$in": list(pins)},
        }
        revisions = {
            "organization_id": org,
            "approved": True,
            "status": "ingested",
            "$or": [
                {"source_id": k, "_id": ObjectId(v), "public_id": v}
                for k, v in pins.items()
            ],
        }
        for name, query in (
            ("knowledge_sources", sources),
            ("knowledge_revisions", revisions),
        ):
            collection = self.database[name]
            if session is None:
                count = await collection.count_documents(query)
            else:
                # Force write conflicts with withdrawal before committing a binding.
                result = await collection.update_many(
                    query, {"$inc": {"binding_epoch": 1}}, session=session
                )
                count = result.matched_count
            if count != len(pins):
                return False
        return True

    async def pinned_chunks(
        self, org: str, pins: Mapping[str, str]
    ) -> tuple[KnowledgeChunk, ...]:
        if not pins or not await self.eligible(org, pins):
            raise ValueError("Knowledge unavailable")
        cursor = self.database["knowledge_chunks"].find(
            {
                "organization_id": org,
                "$or": [
                    {"source_id": k, "revision_id": ObjectId(v)}
                    for k, v in pins.items()
                ],
            }
        )
        return tuple(
            [
                KnowledgeChunk.model_validate(
                    {
                        **doc,
                        "revision_id": str(doc["revision_id"]),
                        "id": doc["public_id"],
                        "chunk_ordinal": doc["ordinal"],
                    }
                )
                async for doc in cursor
            ]
        )

    async def approved_chunks(
        self,
        organization_id: str,
        source_ids: Sequence[str] | None = None,
    ) -> tuple[KnowledgeChunk, ...]:
        query: dict[str, object] = {
            "organization_id": organization_id,
            "approved": True,
        }
        if source_ids is not None:
            query["source_id"] = {"$in": list(source_ids)}
        source_documents = self.database["knowledge_sources"].find(query)
        approved = {str(document["source_id"]) async for document in source_documents}
        result: list[KnowledgeChunk] = []
        if approved:
            async for revision in self.database["knowledge_revisions"].find(
                {
                    "organization_id": organization_id,
                    "source_id": {"$in": list(approved)},
                    "approved": True,
                    "status": "ingested",
                }
            ):
                result.extend(
                    await self.pinned_chunks(
                        organization_id,
                        {str(revision["source_id"]): str(revision["_id"])},
                    )
                )
        return tuple(result)
