"""MongoDB persistence for idempotent enquiry ingestion and callback tasks."""

from __future__ import annotations

from datetime import datetime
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
    "enquiries": _schema(
        {
            "_id": _STR,
            "organization_id": _STR,
            "event_id": _STR,
            "source": {
                "enum": [
                    "website_form",
                    "website_chatbot",
                    "crm",
                    "whatsapp",
                    "meta_lead_forms",
                    "api",
                ]
            },
            "contact_id": _STR,
            "lead_id": _STR,
            "callback_task_id": _STR,
            "payload_hash": _STR,
            "created_at": _DATE,
        }
    ),
    "callback_tasks": _schema(
        {
            "_id": _STR,
            "organization_id": _STR,
            "enquiry_id": _STR,
            "contact_id": _STR,
            "lead_id": _STR,
            "agent_id": _NULL_STR,
            "source": {
                "enum": [
                    "website_form",
                    "website_chatbot",
                    "crm",
                    "whatsapp",
                    "meta_lead_forms",
                    "api",
                ]
            },
            "customer_name": _STR,
            "customer_email": _NULL_STR,
            "customer_phone": _NULL_STR,
            "lead_title": _STR,
            "lead_stage": _STR,
            "outreach_status": {"enum": ["unverified"]},
            "lifecycle_status": {
                "enum": [
                    "enquiry_received",
                    "waiting_for_eligible_callback",
                    "scheduled",
                    "calling",
                    "connected",
                    "completed",
                    "no_answer",
                    "failed",
                    "human_callback_requested",
                    "follow_up_required",
                    "blocked",
                ]
            },
            "blocked_reason": _NULL_STR,
            "technical_call_status": _STR,
            "customer_interest": {
                "enum": ["unknown", "interested", "not_interested", "needs_follow_up"]
            },
            "lead_qualification": {
                "enum": ["pending", "qualified", "unqualified", "disqualified"]
            },
            "required_next_action": {
                "enum": [
                    "await_telephony_connection",
                    "obtain_consent",
                    "call_customer",
                    "human_callback",
                    "book_appointment",
                    "follow_up",
                    "none",
                ]
            },
            "outcome": {"bsonType": ["object", "null"]},
            "attempt_count": _INT,
            "created_at": _DATE,
            "updated_at": _DATE,
        }
    ),
}

_INDEXES: dict[str, list[IndexModel]] = {
    "enquiries": [
        IndexModel(
            [("organization_id", ASCENDING), ("event_id", ASCENDING)],
            unique=True,
            name="enquiries_event_uq",
        ),
    ],
    "callback_tasks": [
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("lifecycle_status", ASCENDING),
                ("created_at", DESCENDING),
            ],
            name="callback_tasks_status_idx",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("contact_id", ASCENDING)],
            name="callback_tasks_contact_idx",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("source", ASCENDING)],
            name="callback_tasks_source_idx",
        ),
    ],
}


async def ensure_callbacks_schema(db: AsyncDatabase[dict[str, Any]]) -> None:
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


class CallbacksRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self.db = db
        self.enquiries = db["enquiries"]
        self.tasks = db["callback_tasks"]
        self.contacts = db["contacts"]
        self.leads = db["leads"]

    async def find_enquiry_by_event(
        self, organization_id: str, event_id: str
    ) -> dict[str, Any] | None:
        return await self.enquiries.find_one(
            {"organization_id": organization_id, "event_id": event_id}
        )

    async def find_contact_by_identity(
        self,
        organization_id: str,
        *,
        email: str | None,
        phone_number: str | None,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any] | None:
        ors: list[dict[str, Any]] = []
        if email:
            ors.append({"email": email})
        if phone_number:
            ors.append({"phone_number": phone_number})
        if not ors:
            return None
        return await self.contacts.find_one(
            {"organization_id": organization_id, "$or": ors},
            session=session,
        )

    async def insert_enquiry(
        self, doc: dict[str, Any], *, session: AsyncClientSession | None = None
    ) -> None:
        await self.enquiries.insert_one(doc, session=session)

    async def insert_task(
        self, doc: dict[str, Any], *, session: AsyncClientSession | None = None
    ) -> None:
        await self.tasks.insert_one(doc, session=session)

    async def get_task(
        self, context: OrganizationContext, task_id: str
    ) -> dict[str, Any] | None:
        return await self.tasks.find_one(
            {"_id": task_id, "organization_id": context.organization_id}
        )

    async def list_tasks(
        self,
        context: OrganizationContext,
        *,
        source: str | None = None,
        lifecycle_status: str | None = None,
        next_action: str | None = None,
        lead_stage: str | None = None,
        q: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"organization_id": context.organization_id}
        if source:
            query["source"] = source
        if lifecycle_status:
            query["lifecycle_status"] = lifecycle_status
        if next_action:
            query["required_next_action"] = next_action
        if lead_stage:
            query["lead_stage"] = lead_stage
        if date_from or date_to:
            created: dict[str, Any] = {}
            if date_from:
                created["$gte"] = date_from
            if date_to:
                created["$lte"] = date_to
            query["created_at"] = created
        if q:
            import re

            regex = {"$regex": re.escape(q), "$options": "i"}
            query["$or"] = [
                {"customer_name": regex},
                {"customer_email": regex},
                {"customer_phone": regex},
                {"lead_title": regex},
            ]
        return (
            await self.tasks.find(query)
            .sort("created_at", DESCENDING)
            .limit(limit)
            .to_list(length=limit)
        )

    async def count_all_tasks(
        self, context: OrganizationContext
    ) -> list[dict[str, Any]]:
        return await self.tasks.find(
            {"organization_id": context.organization_id}
        ).to_list(length=500)
