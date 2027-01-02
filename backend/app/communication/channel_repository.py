"""MongoDB persistence for workspace-scoped communication channel connections."""

from __future__ import annotations

from typing import Any

from pymongo import ASCENDING, DESCENDING, IndexModel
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
_DATE = {"bsonType": "date"}

_VALIDATORS: dict[str, dict[str, Any]] = {
    "channel_connections": _schema(
        {
            "_id": _STR,
            "organization_id": _STR,
            "created_by": _STR,
            "channel_type": {"enum": ["whatsapp", "sms", "email", "telephony"]},
            "display_name": {"bsonType": "string", "minLength": 1, "maxLength": 120},
            "identifier": {"bsonType": "string", "minLength": 2, "maxLength": 160},
            "ownership": {"enum": ["customer_owned", "platform_managed"]},
            "status": {"enum": ["pending_verification", "not_connected"]},
            "capabilities": {
                "bsonType": "array",
                "maxItems": 8,
                "items": _STR,
            },
            "created_at": _DATE,
            "updated_at": _DATE,
        }
    ),
}

_INDEXES: dict[str, list[IndexModel]] = {
    "channel_connections": [
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("channel_type", ASCENDING),
                ("identifier", ASCENDING),
            ],
            unique=True,
            name="channel_connections_identity_uq",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("created_at", DESCENDING)],
            name="channel_connections_org_idx",
        ),
    ],
}


async def ensure_communication_schema(db: AsyncDatabase[dict[str, Any]]) -> None:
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


class ChannelConnectionRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self.db = db
        self.connections = db["channel_connections"]

    async def insert(self, doc: dict[str, Any]) -> None:
        await self.connections.insert_one(doc)

    async def list_by_org(
        self,
        context: OrganizationContext,
        *,
        channel_type: str | None = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"organization_id": context.organization_id}
        if channel_type is not None:
            query["channel_type"] = channel_type
        return (
            await self.connections.find(query)
            .sort("created_at", DESCENDING)
            .to_list(length=100)
        )

    async def delete(self, context: OrganizationContext, channel_id: str) -> bool:
        res = await self.connections.delete_one(
            {"_id": channel_id, "organization_id": context.organization_id}
        )
        return res.deleted_count > 0

    async def workspace_counts(self, context: OrganizationContext) -> dict[str, int]:
        org_filter = {"organization_id": context.organization_id}
        return {
            "customers_count": await self.db["contacts"].count_documents(org_filter),
            "leads_count": await self.db["leads"].count_documents(org_filter),
            "ai_employees_count": await self.db["agents"].count_documents(
                {**org_filter, "status": "active"}
            ),
            "knowledge_sources_count": await self.db[
                "knowledge_sources"
            ].count_documents(org_filter),
            "enquiries_count": await self.db["enquiries"].count_documents(org_filter),
        }
