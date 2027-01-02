"""MongoDB persistence: every agent query is scoped to its workspace."""

from __future__ import annotations

from typing import Any

from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid, OperationFailure

from app.organizations.service import OrganizationContext

_DRAFT: dict[str, Any] = {
    "bsonType": "object",
    "additionalProperties": False,
    "required": [
        "name",
        "template",
        "description",
        "greeting",
        "instructions",
        "personality",
        "languages",
    ],
    "properties": {
        "name": {"bsonType": "string", "minLength": 1, "maxLength": 120},
        "template": {
            "enum": [
                "receptionist",
                "sales",
                "customer_support",
                "appointment",
                "instant_callback",
                "followup",
                "website_chatbot",
                "custom",
            ]
        },
        "description": {"bsonType": "string", "maxLength": 1000},
        "greeting": {"bsonType": "string", "minLength": 1, "maxLength": 500},
        "instructions": {"bsonType": "string", "minLength": 1, "maxLength": 12000},
        "personality": {"bsonType": "string", "maxLength": 1000},
        "languages": {
            "bsonType": "array",
            "minItems": 1,
            "maxItems": 10,
            "uniqueItems": True,
            "items": {"bsonType": "string", "pattern": "^[a-z]{2,3}(-[A-Z]{2})?$"},
        },
        "desired_channels": {
            "bsonType": "array",
            "maxItems": 5,
            "uniqueItems": True,
            "items": {"enum": ["phone", "whatsapp", "sms", "email", "website_chat"]},
        },
        "knowledge_source_ids": {
            "bsonType": "array",
            "maxItems": 50,
            "uniqueItems": True,
            "items": {"bsonType": "string"},
        },
        "callback_config": {
            "bsonType": ["object", "null"],
            "additionalProperties": False,
            "required": [
                "objectives",
                "custom_objective",
                "lead_sources",
                "callback_delay_seconds",
                "calling_hours_start",
                "calling_hours_end",
                "timezone",
                "max_retries",
                "retry_interval_minutes",
                "human_callback_rules",
                "appointment_rules",
                "qualification_criteria",
            ],
            "properties": {
                "objectives": {
                    "bsonType": "array",
                    "maxItems": 12,
                    "items": {"bsonType": "string"},
                },
                "custom_objective": {"bsonType": "string", "maxLength": 500},
                "lead_sources": {
                    "bsonType": "array",
                    "maxItems": 6,
                    "items": {
                        "enum": [
                            "website_form",
                            "website_chatbot",
                            "crm",
                            "whatsapp",
                            "meta_lead_forms",
                            "api",
                        ]
                    },
                },
                "callback_delay_seconds": {
                    "bsonType": ["int", "long"],
                    "minimum": 0,
                    "maximum": 86400,
                },
                "calling_hours_start": {"bsonType": "string", "maxLength": 5},
                "calling_hours_end": {"bsonType": "string", "maxLength": 5},
                "timezone": {"bsonType": "string", "minLength": 1, "maxLength": 64},
                "max_retries": {
                    "bsonType": ["int", "long"],
                    "minimum": 0,
                    "maximum": 10,
                },
                "retry_interval_minutes": {
                    "bsonType": ["int", "long"],
                    "minimum": 5,
                    "maximum": 1440,
                },
                "human_callback_rules": {"bsonType": "string", "maxLength": 1000},
                "appointment_rules": {"bsonType": "string", "maxLength": 1000},
                "qualification_criteria": {"bsonType": "string", "maxLength": 1000},
            },
        },
        "workflow_config": {
            "bsonType": ["object", "null"],
        },
    },
}


def _document(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "$jsonSchema": {
            "bsonType": "object",
            "required": list(properties),
            "additionalProperties": False,
            "properties": properties,
        }
    }


_STRING = {"bsonType": "string"}
_DATE = {"bsonType": "date"}
_INT = {"bsonType": ["int", "long"], "minimum": 0}
_VALIDATORS = {
    "agents": _document(
        {
            "_id": _STRING,
            "organization_id": _STRING,
            "created_by": _STRING,
            "creation_key": _STRING,
            "creation_name": _STRING,
            "creation_template": _STRING,
            "draft": _DRAFT,
            "status": {"enum": ["active", "archived"]},
            "revision": {"bsonType": ["int", "long"], "minimum": 1},
            "version_number": _INT,
            "published_version_id": {"bsonType": ["string", "null"]},
            "created_at": _DATE,
            "updated_at": _DATE,
        }
    ),
    "agent_versions": _document(
        {
            "_id": _STRING,
            "organization_id": _STRING,
            "agent_id": _STRING,
            "number": {"bsonType": ["int", "long"], "minimum": 1},
            "configuration": _DRAFT,
            "published_by": _STRING,
            "published_at": _DATE,
        }
    ),
    "agent_audit_events": _document(
        {
            "_id": _STRING,
            "organization_id": _STRING,
            "agent_id": _STRING,
            "actor_user_id": _STRING,
            "event_type": {
                "enum": ["created", "updated", "published", "restored", "archived"]
            },
            "revision": {"bsonType": ["int", "long"], "minimum": 1},
            "created_at": _DATE,
        }
    ),
}
_INDEXES = {
    "agents": [
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("created_by", ASCENDING),
                ("creation_key", ASCENDING),
            ],
            unique=True,
            name="agent_creation_uq",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("status", ASCENDING), ("_id", ASCENDING)],
            name="agent_list_idx",
        ),
    ],
    "agent_versions": [
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("agent_id", ASCENDING),
                ("number", DESCENDING),
            ],
            unique=True,
            name="agent_version_uq",
        )
    ],
    "agent_audit_events": [
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("agent_id", ASCENDING),
                ("created_at", DESCENDING),
            ],
            name="agent_audit_idx",
        )
    ],
}


async def ensure_agent_schema(db: AsyncDatabase[dict[str, Any]]) -> None:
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


class AgentRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self.agents = db["agents"]
        self.versions = db["agent_versions"]
        self.events = db["agent_audit_events"]

    @staticmethod
    def scope(context: OrganizationContext, agent_id: str) -> dict[str, str]:
        return {"_id": agent_id, "organization_id": context.organization_id}

    async def get(
        self,
        context: OrganizationContext,
        agent_id: str,
        *,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any] | None:
        return await self.agents.find_one(
            self.scope(context, agent_id), session=session
        )

    async def find_creation(
        self, context: OrganizationContext, creation_key: str
    ) -> dict[str, Any] | None:
        return await self.agents.find_one(
            {
                "organization_id": context.organization_id,
                "created_by": context.actor_user_id,
                "creation_key": creation_key,
            }
        )

    async def create(
        self,
        context: OrganizationContext,
        document: dict[str, Any],
        *,
        session: AsyncClientSession,
    ) -> None:
        await self.agents.insert_one(
            {
                **document,
                "organization_id": context.organization_id,
                "created_by": context.actor_user_id,
            },
            session=session,
        )

    async def list(
        self,
        context: OrganizationContext,
        *,
        include_archived: bool,
        offset: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"organization_id": context.organization_id}
        if not include_archived:
            query["status"] = "active"
        return (
            await self.agents.find(query)
            .sort("_id", ASCENDING)
            .skip(offset)
            .limit(limit)
            .to_list(length=limit)
        )

    async def mutate(
        self,
        context: OrganizationContext,
        agent_id: str,
        revision: int,
        changes: dict[str, Any],
        *,
        session: AsyncClientSession,
    ) -> dict[str, Any] | None:
        return await self.agents.find_one_and_update(
            {**self.scope(context, agent_id), "status": "active", "revision": revision},
            {"$set": changes, "$inc": {"revision": 1}},
            session=session,
            return_document=ReturnDocument.AFTER,
        )

    async def insert_version(
        self,
        context: OrganizationContext,
        agent_id: str,
        document: dict[str, Any],
        *,
        session: AsyncClientSession,
    ) -> None:
        await self.versions.insert_one(
            {
                **document,
                "organization_id": context.organization_id,
                "agent_id": agent_id,
                "published_by": context.actor_user_id,
            },
            session=session,
        )

    async def get_version(
        self,
        context: OrganizationContext,
        agent_id: str,
        version_id: str,
        *,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any] | None:
        return await self.versions.find_one(
            {
                "_id": version_id,
                "organization_id": context.organization_id,
                "agent_id": agent_id,
            },
            session=session,
        )

    async def list_versions(
        self, context: OrganizationContext, agent_id: str, *, offset: int, limit: int
    ) -> Any:
        return (
            await self.versions.find(
                {"organization_id": context.organization_id, "agent_id": agent_id}
            )
            .sort("number", DESCENDING)
            .skip(offset)
            .limit(limit)
            .to_list(length=limit)
        )

    async def audit(
        self,
        context: OrganizationContext,
        agent_id: str,
        event: dict[str, Any],
        *,
        session: AsyncClientSession,
    ) -> None:
        await self.events.insert_one(
            {
                **event,
                "organization_id": context.organization_id,
                "agent_id": agent_id,
                "actor_user_id": context.actor_user_id,
            },
            session=session,
        )
