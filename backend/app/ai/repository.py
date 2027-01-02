"""MongoDB persistence for workspace-scoped AI conversations."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument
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

_CITATION_SCHEMA: dict[str, Any] = {
    "bsonType": "object",
    "additionalProperties": False,
    "required": ["source_id", "source_title", "source_type"],
    "properties": {
        "source_id": _STR,
        "source_title": _STR,
        "source_type": _STR,
        "page_number": {"bsonType": ["int", "long", "null"]},
        "source_url": _NULL_STR,
    },
}

_PROPOSED_ACTION_SCHEMA: dict[str, Any] = {
    "bsonType": "object",
    "additionalProperties": False,
    "required": ["action", "summary", "arguments", "requires_confirmation", "executed"],
    "properties": {
        "action": _STR,
        "summary": _STR,
        "arguments": {"bsonType": "object"},
        "requires_confirmation": {"enum": [True]},
        "executed": {"enum": [False]},
    },
}

_MESSAGE_SCHEMA: dict[str, Any] = {
    "bsonType": "object",
    "additionalProperties": False,
    "required": ["role", "content", "created_at", "citations", "proposed_actions"],
    "properties": {
        "role": {"enum": ["user", "assistant"]},
        "content": _STR,
        "created_at": _DATE,
        "citations": {"bsonType": "array", "items": _CITATION_SCHEMA},
        "proposed_actions": {"bsonType": "array", "items": _PROPOSED_ACTION_SCHEMA},
    },
}

_OUTCOME_SCHEMA: dict[str, Any] = {
    "bsonType": "object",
    "additionalProperties": False,
    "required": [
        "customer_requirements",
        "budget",
        "preferred_location",
        "product_preference",
        "interest_classification",
        "evidence",
        "qualification_reason",
        "conversation_summary",
        "human_callback_requested",
        "appointment_requested",
        "followup_requested",
        "proposed_next_action",
        "customer_issue",
        "resolution_status",
        "unresolved_questions",
        "requested_service",
        "preferred_datetime",
        "booking_request_status",
    ],
    "properties": {
        "customer_requirements": _STR,
        "budget": _NULL_STR,
        "preferred_location": _NULL_STR,
        "product_preference": _NULL_STR,
        "interest_classification": {
            "enum": ["unknown", "interested", "not_interested", "needs_follow_up"]
        },
        "evidence": _STR,
        "qualification_reason": _STR,
        "conversation_summary": _STR,
        "human_callback_requested": {"bsonType": "bool"},
        "appointment_requested": {"bsonType": "bool"},
        "followup_requested": {"bsonType": "bool"},
        "proposed_next_action": _STR,
        "customer_issue": _NULL_STR,
        "resolution_status": {
            "enum": ["unknown", "resolved", "unresolved", "escalated"]
        },
        "unresolved_questions": {"bsonType": "array", "items": _STR},
        "requested_service": _NULL_STR,
        "preferred_datetime": _NULL_STR,
        "booking_request_status": {"enum": ["none", "pending_availability"]},
    },
}

_VALIDATORS: dict[str, dict[str, Any]] = {
    "ai_conversations": _schema(
        {
            "_id": _STR,
            "organization_id": _STR,
            "agent_id": _STR,
            "agent_name": _STR,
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
            "mode": {"enum": ["playground", "live"]},
            "config_target": {"enum": ["draft", "published"]},
            "published_version_id": _NULL_STR,
            "revision": {"bsonType": ["int", "long"], "minimum": 1},
            "status": {"enum": ["active", "closed"]},
            "customer_name": _NULL_STR,
            "language_hint": _NULL_STR,
            "created_by": _STR,
            "messages": {"bsonType": "array", "items": _MESSAGE_SCHEMA},
            "citations": {"bsonType": "array", "items": _CITATION_SCHEMA},
            "proposed_actions": {"bsonType": "array", "items": _PROPOSED_ACTION_SCHEMA},
            "outcome": _OUTCOME_SCHEMA,
            "usage": {
                "bsonType": "object",
                "additionalProperties": False,
                "required": ["input_tokens", "output_tokens", "total_tokens"],
                "properties": {
                    "input_tokens": _INT,
                    "output_tokens": _INT,
                    "total_tokens": _INT,
                },
            },
            "provider": _STR,
            "model": _STR,
            "latency_ms": {"bsonType": ["int", "long", "null"]},
            "created_at": _DATE,
            "updated_at": _DATE,
        }
    )
}

_INDEXES: dict[str, list[IndexModel]] = {
    "ai_conversations": [
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("agent_id", ASCENDING),
                ("updated_at", DESCENDING),
            ],
            name="ai_conversations_org_agent_updated_idx",
        )
    ]
}


async def ensure_ai_schema(db: AsyncDatabase[dict[str, Any]]) -> None:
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
        else:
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


class AIConversationRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self.conversations = db["ai_conversations"]

    async def create(
        self, context: OrganizationContext, doc: dict[str, Any]
    ) -> dict[str, Any]:
        payload = {
            **doc,
            "organization_id": context.organization_id,
            "created_by": context.actor_user_id,
        }
        await self.conversations.insert_one(payload)
        return payload

    async def get(
        self, context: OrganizationContext, conversation_id: str
    ) -> dict[str, Any] | None:
        return await self.conversations.find_one(
            {"_id": conversation_id, "organization_id": context.organization_id}
        )

    async def list_for_agent(
        self,
        context: OrganizationContext,
        agent_id: str,
        *,
        mode: str | None = None,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {
            "organization_id": context.organization_id,
            "agent_id": agent_id,
        }
        if mode is not None:
            query["mode"] = mode
        return (
            await self.conversations.find(query)
            .sort("updated_at", DESCENDING)
            .limit(limit)
            .to_list(length=limit)
        )

    async def append_turn(
        self,
        context: OrganizationContext,
        conversation_id: str,
        *,
        revision: int,
        new_messages: list[dict[str, Any]],
        citations: list[dict[str, Any]],
        proposed_actions: list[dict[str, Any]],
        outcome: dict[str, Any],
        input_tokens_delta: int,
        output_tokens_delta: int,
        total_tokens_delta: int,
        provider: str,
        model: str,
        latency_ms: int,
        updated_at: datetime,
    ) -> dict[str, Any] | None:
        return await self.conversations.find_one_and_update(
            {
                "_id": conversation_id,
                "organization_id": context.organization_id,
                "revision": revision,
            },
            {
                "$push": {"messages": {"$each": new_messages}},
                "$inc": {
                    "revision": 1,
                    "usage.input_tokens": input_tokens_delta,
                    "usage.output_tokens": output_tokens_delta,
                    "usage.total_tokens": total_tokens_delta,
                },
                "$set": {
                    "citations": citations,
                    "proposed_actions": proposed_actions,
                    "outcome": outcome,
                    "provider": provider,
                    "model": model,
                    "latency_ms": latency_ms,
                    "updated_at": updated_at,
                },
            },
            return_document=ReturnDocument.AFTER,
        )
