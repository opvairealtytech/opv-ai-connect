"""Tenant-scoped People collections; schema initialization never drops data."""

from __future__ import annotations

import re
from typing import Any, Literal

from pymongo import ASCENDING, IndexModel, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid, OperationFailure

from app.organizations.service import OrganizationContext

Resource = Literal["contacts", "leads"]

_STRING = {"bsonType": "string"}
_DATE = {"bsonType": "date"}
_COMMON: dict[str, Any] = {
    "_id": _STRING,
    "organization_id": _STRING,
    "created_by": _STRING,
    "creation_key": _STRING,
    "creation_fingerprint": _STRING,
    "revision": {"bsonType": ["int", "long"], "minimum": 1},
    "created_at": _DATE,
    "updated_at": _DATE,
}


def _document(properties: dict[str, Any]) -> dict[str, Any]:
    fields = {**_COMMON, **properties}
    return {
        "$jsonSchema": {
            "bsonType": "object",
            "required": list(fields),
            "additionalProperties": False,
            "properties": fields,
        }
    }


_VALIDATORS = {
    "contacts": _document(
        {
            "display_name": {"bsonType": "string", "minLength": 1, "maxLength": 120},
            "email": {"bsonType": ["string", "null"], "maxLength": 254},
            "phone_number": {
                "bsonType": ["string", "null"],
                "pattern": r"^\+[1-9][0-9]{7,14}$",
            },
            "company": {"bsonType": "string", "maxLength": 120},
            "outreach_status": {"enum": ["unverified"]},
        }
    ),
    "leads": _document(
        {
            "contact_id": _STRING,
            "title": {"bsonType": "string", "minLength": 1, "maxLength": 160},
            "stage": {"enum": ["new", "contacted", "qualified", "won", "lost"]},
            "notes": {"bsonType": "string", "maxLength": 2000},
        }
    ),
}


_VALIDATORS["contacts"]["$jsonSchema"]["anyOf"] = [
    {"properties": {"email": {"bsonType": "string", "minLength": 1}}},
    {"properties": {"phone_number": {"bsonType": "string"}}},
]


def _creation_index(name: str) -> IndexModel:
    return IndexModel(
        [
            ("organization_id", ASCENDING),
            ("created_by", ASCENDING),
            ("creation_key", ASCENDING),
        ],
        unique=True,
        name=f"{name}_creation_uq",
    )


_INDEXES = {
    "contacts": [
        _creation_index("contacts"),
        IndexModel(
            [("organization_id", ASCENDING), ("email", ASCENDING)],
            unique=True,
            partialFilterExpression={"email": {"$type": "string"}},
            name="contacts_email_uq",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("phone_number", ASCENDING)],
            unique=True,
            partialFilterExpression={"phone_number": {"$type": "string"}},
            name="contacts_phone_uq",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("_id", ASCENDING)],
            name="contacts_list_idx",
        ),
    ],
    "leads": [
        _creation_index("leads"),
        IndexModel(
            [("organization_id", ASCENDING), ("_id", ASCENDING)],
            name="leads_list_idx",
        ),
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("contact_id", ASCENDING),
                ("_id", ASCENDING),
            ],
            name="leads_contact_idx",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("stage", ASCENDING), ("_id", ASCENDING)],
            name="leads_stage_idx",
        ),
    ],
}


async def ensure_people_schema(db: AsyncDatabase[dict[str, Any]]) -> None:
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
        options = await db[name].options()
        if (
            options.get("validator") != validator
            or options.get("validationLevel", "strict") != "strict"
            or options.get("validationAction", "error") != "error"
        ):
            raise RuntimeError(f"People schema mismatch: {name}")
        await db[name].create_indexes(_INDEXES[name])


class PeopleRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self.db = db

    @staticmethod
    def _scope(context: OrganizationContext, record_id: str) -> dict[str, str]:
        return {"organization_id": context.organization_id, "_id": record_id}

    async def get(
        self, resource: Resource, context: OrganizationContext, record_id: str
    ) -> dict[str, Any] | None:
        return await self.db[resource].find_one(self._scope(context, record_id))

    async def find_creation(
        self, resource: Resource, context: OrganizationContext, key: str
    ) -> dict[str, Any] | None:
        return await self.db[resource].find_one(
            {
                "organization_id": context.organization_id,
                "created_by": context.actor_user_id,
                "creation_key": key,
            }
        )

    async def insert(
        self, resource: Resource, context: OrganizationContext, row: dict[str, Any]
    ) -> None:
        await self.db[resource].insert_one(
            {
                **row,
                "organization_id": context.organization_id,
                "created_by": context.actor_user_id,
            }
        )

    async def update(
        self,
        resource: Resource,
        context: OrganizationContext,
        record_id: str,
        revision: int,
        changes: dict[str, Any],
    ) -> dict[str, Any] | None:
        return await self.db[resource].find_one_and_update(
            {**self._scope(context, record_id), "revision": revision},
            {"$set": changes, "$inc": {"revision": 1}},
            return_document=ReturnDocument.AFTER,
        )

    async def list(
        self,
        resource: Resource,
        context: OrganizationContext,
        *,
        offset: int,
        limit: int,
        search: str = "",
        contact_id: str | None = None,
        stage: str | None = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"organization_id": context.organization_id}
        if resource == "contacts" and search:
            term = "^" + re.escape(search)
            query["$or"] = [
                {field: {"$regex": term, "$options": "i"}}
                for field in ("display_name", "email", "phone_number", "company")
            ]
        if resource == "leads":
            if contact_id is not None:
                query["contact_id"] = contact_id
            if stage is not None:
                query["stage"] = stage
            if search:
                query["title"] = {"$regex": "^" + re.escape(search), "$options": "i"}
        return await (
            self.db[resource]
            .find(query)
            .sort("_id", ASCENDING)
            .skip(offset)
            .limit(limit)
            .to_list(length=limit)
        )
