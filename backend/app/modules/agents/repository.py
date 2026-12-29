from __future__ import annotations

from collections.abc import AsyncIterable
from typing import cast

from bson import ObjectId

from app.db.repository import Database
from app.modules.agents.models import AgentDocument, AgentVersionDocument


class AgentRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def get(
        self, organization_id: ObjectId, agent_id: ObjectId
    ) -> AgentDocument | None:
        document = await self.database["agent_definitions"].find_one(
            {
                "_id": agent_id,
                "organization_id": organization_id,
                "deleted_at": None,
            }
        )
        return AgentDocument.model_validate(document) if document is not None else None

    async def active_version_id(
        self, organization_id: ObjectId, agent_id: ObjectId
    ) -> ObjectId | None:
        # Draft contents are never read into execution, even when editing concurrently.
        row = await self.database["agent_definitions"].find_one(
            {
                "organization_id": organization_id,
                "_id": agent_id,
                "status": "active",
                "deleted_at": None,
            },
            {"current_version_id": 1},
        )
        current = row.get("current_version_id") if row else None
        return current if isinstance(current, ObjectId) else None

    async def list_agents(
        self, organization_id: ObjectId, *, limit: int, offset: int
    ) -> list[AgentDocument]:
        cursor = (
            self.database["agent_definitions"]
            .find({"organization_id": organization_id, "deleted_at": None})
            .sort([("name", 1), ("_id", 1)])
            .skip(offset)
            .limit(limit)
        )
        return [AgentDocument.model_validate(item) async for item in cursor]

    async def get_version(
        self, organization_id: ObjectId, agent_id: ObjectId, version_id: ObjectId
    ) -> AgentVersionDocument | None:
        document = await self.database["agent_versions"].find_one(
            {
                "_id": version_id,
                "organization_id": organization_id,
                "agent_id": agent_id,
            }
        )
        return (
            AgentVersionDocument.model_validate(document)
            if document is not None
            else None
        )

    async def list_versions(
        self, organization_id: ObjectId, agent_id: ObjectId, *, limit: int, offset: int
    ) -> list[AgentVersionDocument]:
        cursor = cast(
            AsyncIterable[dict[str, object]],
            self.database["agent_versions"]
            .find({"organization_id": organization_id, "agent_id": agent_id})
            .sort([("ordinal", -1), ("_id", -1)])
            .skip(offset)
            .limit(limit),
        )
        return [AgentVersionDocument.model_validate(item) async for item in cursor]
