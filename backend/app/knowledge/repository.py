"""MongoDB persistence for shared workspace knowledge sources and chunks."""

from __future__ import annotations

import re
from typing import Any

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid, OperationFailure

from app.organizations.service import OrganizationContext


def _schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "$jsonSchema": {
            "bsonType": "object",
            "required": list(properties),
            "additionalProperties": False,
            "properties": properties,
        }
    }


_STR = {"bsonType": "string"}
_NULL_STR = {"bsonType": ["string", "null"]}
_INT = {"bsonType": ["int", "long"], "minimum": 0}
_DATE = {"bsonType": "date"}

_VALIDATORS: dict[str, dict[str, Any]] = {
    "knowledge_sources": _schema(
        {
            "_id": _STR,
            "organization_id": _STR,
            "created_by": _STR,
            "title": {"bsonType": "string", "minLength": 1, "maxLength": 160},
            "source_type": {
                "enum": ["website", "pdf", "docx", "text", "faq", "manual"]
            },
            "status": {
                "enum": [
                    "uploaded",
                    "processing",
                    "ready",
                    "failed",
                    "ocr_required",
                    "unsupported",
                ]
            },
            "error_detail": _NULL_STR,
            "source_url": _NULL_STR,
            "filename": _NULL_STR,
            "content_hash": _STR,
            "raw_content": _NULL_STR,
            "page_count": _INT,
            "chunk_count": _INT,
            "assigned_agent_ids": {
                "bsonType": "array",
                "items": _STR,
            },
            "created_at": _DATE,
            "updated_at": _DATE,
        }
    ),
    "knowledge_chunks": _schema(
        {
            "_id": _STR,
            "organization_id": _STR,
            "source_id": _STR,
            "chunk_index": _INT,
            "page_number": {"bsonType": ["int", "long", "null"]},
            "source_url": _NULL_STR,
            "text": _STR,
            "text_lower": _STR,
            "created_at": _DATE,
        }
    ),
}

_INDEXES: dict[str, list[IndexModel]] = {
    "knowledge_sources": [
        IndexModel(
            [("organization_id", ASCENDING), ("created_at", DESCENDING)],
            name="knowledge_sources_org_idx",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("assigned_agent_ids", ASCENDING)],
            name="knowledge_sources_agent_idx",
        ),
    ],
    "knowledge_chunks": [
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("source_id", ASCENDING),
                ("chunk_index", ASCENDING),
            ],
            name="knowledge_chunks_source_idx",
        ),
    ],
}


async def ensure_knowledge_schema(db: AsyncDatabase[dict[str, Any]]) -> None:
    existing = set(await db.list_collection_names())
    for name, validator in _VALIDATORS.items():
        if name not in existing:
            try:
                await db.create_collection(
                    name,
                    validator=validator,
                    validationLevel="strict",
                    validationAction="error",
                )
            except CollectionInvalid:
                pass
            except OperationFailure as exc:
                if exc.code != 48:
                    raise
        else:
            options = await db[name].options()
            if (
                options.get("validator") != validator
                or options.get("validationLevel", "strict") != "strict"
                or options.get("validationAction", "error") != "error"
            ):
                try:
                    await db.command(
                        {
                            "collMod": name,
                            "validator": validator,
                            "validationLevel": "strict",
                            "validationAction": "error",
                        }
                    )
                except OperationFailure:
                    pass
        await db[name].create_indexes(_INDEXES[name])


class KnowledgeRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self.sources = db["knowledge_sources"]
        self.chunks = db["knowledge_chunks"]

    async def insert_source(
        self, doc: dict[str, Any], *, session: AsyncClientSession | None = None
    ) -> None:
        await self.sources.insert_one(doc, session=session)

    async def get_source(
        self, context: OrganizationContext, source_id: str
    ) -> dict[str, Any] | None:
        return await self.sources.find_one(
            {"_id": source_id, "organization_id": context.organization_id}
        )

    async def list_sources(
        self,
        context: OrganizationContext,
        *,
        offset: int,
        limit: int,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"organization_id": context.organization_id}
        if agent_id is not None:
            query["assigned_agent_ids"] = agent_id
        return (
            await self.sources.find(query)
            .sort("created_at", DESCENDING)
            .skip(offset)
            .limit(limit)
            .to_list(length=limit)
        )

    async def update_source(
        self,
        context: OrganizationContext,
        source_id: str,
        updates: dict[str, Any],
        *,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any] | None:
        return await self.sources.find_one_and_update(
            {"_id": source_id, "organization_id": context.organization_id},
            {"$set": updates},
            session=session,
            return_document=True,
        )

    async def replace_chunks(
        self,
        context: OrganizationContext,
        source_id: str,
        chunk_docs: list[dict[str, Any]],
        *,
        session: AsyncClientSession | None = None,
    ) -> None:
        await self.chunks.delete_many(
            {"organization_id": context.organization_id, "source_id": source_id},
            session=session,
        )
        if chunk_docs:
            await self.chunks.insert_many(chunk_docs, session=session)

    async def list_chunks(
        self, context: OrganizationContext, source_id: str, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        return (
            await self.chunks.find(
                {"organization_id": context.organization_id, "source_id": source_id}
            )
            .sort("chunk_index", ASCENDING)
            .limit(limit)
            .to_list(length=limit)
        )

    async def delete_source(
        self,
        context: OrganizationContext,
        source_id: str,
        *,
        session: AsyncClientSession | None = None,
    ) -> bool:
        await self.chunks.delete_many(
            {"organization_id": context.organization_id, "source_id": source_id},
            session=session,
        )
        res = await self.sources.delete_one(
            {"_id": source_id, "organization_id": context.organization_id},
            session=session,
        )
        return res.deleted_count > 0

    async def lexical_search(
        self,
        context: OrganizationContext,
        *,
        query: str,
        agent_id: str | None = None,
        limit: int = 5,
    ) -> list[tuple[float, dict[str, Any], dict[str, Any]]]:
        """Workspace-scoped lexical retrieval over ready knowledge sources."""
        source_filter: dict[str, Any] = {
            "organization_id": context.organization_id,
            "status": "ready",
        }
        if agent_id is not None:
            source_filter["assigned_agent_ids"] = agent_id
        ready_sources = await self.sources.find(source_filter).to_list(length=100)
        if not ready_sources:
            return []

        source_map = {str(s["_id"]): s for s in ready_sources}
        terms = [t for t in re.findall(r"[a-z0-9]{2,}", query.lower()) if len(t) >= 2]
        if not terms:
            return []

        pattern = "|".join(re.escape(t) for t in terms[:12])
        candidates = (
            await self.chunks.find(
                {
                    "organization_id": context.organization_id,
                    "source_id": {"$in": list(source_map.keys())},
                    "text_lower": {"$regex": pattern},
                }
            )
            .limit(200)
            .to_list(length=200)
        )

        scored: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
        for chunk in candidates:
            body = str(chunk["text_lower"])
            matches = sum(1 for t in terms if t in body)
            if matches > 0:
                score = round(matches / len(terms), 4)
                scored.append((score, chunk, source_map[str(chunk["source_id"])]))
        scored.sort(key=lambda item: item[0], reverse=True)
        return scored[:limit]
