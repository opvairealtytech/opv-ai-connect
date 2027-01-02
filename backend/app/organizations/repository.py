"""Tenant-scoped workspace persistence and additive schema initialization."""

from __future__ import annotations

from typing import Any

from pymongo import ASCENDING, IndexModel
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid, OperationFailure

VALIDATORS: dict[str, dict[str, Any]] = {
    "organizations": {
        "$jsonSchema": {
            "bsonType": "object",
            "additionalProperties": False,
            "required": [
                "_id",
                "name",
                "created_by",
                "creation_key",
                "status",
                "created_at",
            ],
            "properties": {
                "_id": {"bsonType": "string"},
                "name": {"bsonType": "string", "minLength": 1, "maxLength": 120},
                "created_by": {"bsonType": "string"},
                "creation_key": {"bsonType": "string"},
                "status": {"enum": ["active", "archived"]},
                "created_at": {"bsonType": "date"},
            },
        }
    },
    "memberships": {
        "$jsonSchema": {
            "bsonType": "object",
            "additionalProperties": False,
            "required": [
                "_id",
                "organization_id",
                "user_id",
                "role",
                "status",
                "created_at",
            ],
            "properties": {
                "_id": {"bsonType": "string"},
                "organization_id": {"bsonType": "string"},
                "user_id": {"bsonType": "string"},
                "role": {"enum": ["owner", "admin", "member"]},
                "status": {"enum": ["active", "suspended", "removed"]},
                "created_at": {"bsonType": "date"},
            },
        }
    },
}

INDEXES = {
    "organizations": [
        IndexModel(
            [("created_by", ASCENDING), ("creation_key", ASCENDING)],
            unique=True,
            name="workspace_creation_key_uq",
        )
    ],
    "memberships": [
        IndexModel(
            [("organization_id", ASCENDING), ("user_id", ASCENDING)],
            unique=True,
            name="workspace_member_uq",
        ),
        IndexModel(
            [
                ("user_id", ASCENDING),
                ("status", ASCENDING),
                ("organization_id", ASCENDING),
            ],
            name="workspace_member_list_idx",
        ),
    ],
}


async def ensure_organization_schema(db: AsyncDatabase[dict[str, Any]]) -> None:
    """Only create missing collections; never rewrite existing validators."""
    existing = set(await db.list_collection_names())
    for name, validator in VALIDATORS.items():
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
                if exc.code != 48:  # NamespaceExists during concurrent startup
                    raise
        options = await db[name].options()
        if (
            options.get("validator") != validator
            or options.get("validationLevel", "strict") != "strict"
            or options.get("validationAction", "error") != "error"
        ):
            raise RuntimeError(f"Workspace schema mismatch: {name}")
        await db[name].create_indexes(INDEXES[name])


class OrganizationRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self.organizations = db["organizations"]
        self.memberships = db["memberships"]

    async def create(
        self,
        organization: dict[str, Any],
        membership: dict[str, Any],
        *,
        session: AsyncClientSession,
    ) -> None:
        await self.organizations.insert_one(organization, session=session)
        await self.memberships.insert_one(membership, session=session)

    async def find_creation(
        self, user_id: str, creation_key: str
    ) -> dict[str, Any] | None:
        return await self.organizations.find_one(
            {"created_by": user_id, "creation_key": creation_key}
        )

    def _accessible_pipeline(self, user_id: str) -> list[dict[str, Any]]:
        return [
            {
                "$match": {
                    "user_id": user_id,
                    "status": "active",
                    "role": {"$in": ["owner", "admin", "member"]},
                }
            },
            {
                "$lookup": {
                    "from": "organizations",
                    "localField": "organization_id",
                    "foreignField": "_id",
                    "as": "organization",
                }
            },
            {"$unwind": "$organization"},
            {"$match": {"organization.status": "active"}},
            {
                "$project": {
                    "_id": 0,
                    "id": "$organization._id",
                    "name": "$organization.name",
                    "role": 1,
                    "created_at": "$organization.created_at",
                }
            },
        ]

    async def find_accessible(
        self, user_id: str, organization_id: str
    ) -> dict[str, Any] | None:
        pipeline = self._accessible_pipeline(user_id)
        pipeline[0]["$match"]["organization_id"] = organization_id
        cursor = await self.memberships.aggregate([*pipeline, {"$limit": 1}])
        rows = await cursor.to_list(length=1)
        return rows[0] if rows else None

    async def list_accessible(
        self, user_id: str, *, offset: int, limit: int
    ) -> list[dict[str, Any]]:
        pipeline = self._accessible_pipeline(user_id)
        cursor = await self.memberships.aggregate(
            [*pipeline, {"$sort": {"id": 1}}, {"$skip": offset}, {"$limit": limit}]
        )
        return await cursor.to_list(length=limit)
