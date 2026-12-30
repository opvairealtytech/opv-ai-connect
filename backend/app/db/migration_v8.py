from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from bson.json_util import dumps
from pymongo import ASCENDING, IndexModel

from app.db.migration_v7 import (
    IDEMPOTENCY_COLLECTION,
    IDEMPOTENCY_INDEX,
    IDEMPOTENCY_VALIDATOR,
)
from app.db.repository import Database

SCHEMA_VERSION = 8
SCHEMA_VERSION_COLLECTION = "opv_schema_versions"
SCHEMA_KEY = "opv-ai-connect"

INVITATION_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "_id",
            "organization_id",
            "email",
            "normalized_email",
            "role_digest",
            "role_id",
            "invited_by",
            "token_digest",
            "status",
            "expires_at",
            "resend_count",
            "last_sent_at",
            "created_at",
            "updated_at",
        ],
        "properties": {
            "_id": {"bsonType": "objectId"},
            "organization_id": {"bsonType": "objectId"},
            "email": {"bsonType": "string"},
            "normalized_email": {"bsonType": "string"},
            "role_digest": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "role_id": {"bsonType": "objectId"},
            "invited_by": {"bsonType": "objectId"},
            "token_digest": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "status": {"enum": ["pending", "accepted", "cancelled", "expired"]},
            "expires_at": {"bsonType": "date"},
            "resend_count": {"bsonType": "int", "minimum": 0},
            "last_sent_at": {"bsonType": "date"},
            "accepted_at": {"bsonType": ["date", "null"]},
            "accepted_user_id": {"bsonType": ["objectId", "null"]},
            "cancelled_at": {"bsonType": ["date", "null"]},
            "created_at": {"bsonType": "date"},
            "updated_at": {"bsonType": "date"},
        },
        "additionalProperties": False,
    }
}

OUTBOX_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "_id",
            "invitation_id",
            "organization_id",
            "invited_by",
            "generation",
            "delivery_id",
            "channel",
            "encrypted_recipient",
            "encrypted_message",
            "status",
            "attempts",
            "available_at",
            "expires_at",
            "created_at",
            "updated_at",
        ],
        "properties": {
            "_id": {"bsonType": "objectId"},
            "invitation_id": {"bsonType": "objectId"},
            "organization_id": {"bsonType": "objectId"},
            "invited_by": {"bsonType": "objectId"},
            "generation": {"bsonType": "int", "minimum": 0},
            "delivery_id": {"bsonType": "string"},
            "channel": {"enum": ["email"]},
            "encrypted_recipient": {"bsonType": "string"},
            "encrypted_message": {"bsonType": "string"},
            "status": {"enum": ["pending", "processing", "sent", "failed"]},
            "attempts": {"bsonType": "int", "minimum": 0},
            "available_at": {"bsonType": "date"},
            "expires_at": {"bsonType": "date"},
            "lease_until": {"bsonType": ["date", "null"]},
            "lease_token": {"bsonType": ["string", "null"]},
            "provider_reference": {"bsonType": ["string", "null"]},
            "provider_status": {"bsonType": ["string", "null"]},
            "provider_event_id": {"bsonType": ["string", "null"]},
            "provider_event_at": {"bsonType": ["date", "null"]},
            "provider_event_rank": {"bsonType": ["int", "long"]},
            "created_at": {"bsonType": "date"},
            "updated_at": {"bsonType": "date"},
        },
        "additionalProperties": False,
    }
}


INVITATIONS = "organization_invitations"
OUTBOX = "organization_invitation_outbox"
VALIDATORS = {INVITATIONS: INVITATION_VALIDATOR, OUTBOX: OUTBOX_VALIDATOR}
INDEXES = {
    INVITATIONS: [
        IndexModel(
            (("organization_id", ASCENDING), ("normalized_email", ASCENDING)),
            name="organization_invitations_org_email_pending",
            unique=True,
            partialFilterExpression={"status": "pending"},
        ),
        IndexModel(
            (("token_digest", ASCENDING),),
            name="organization_invitations_token_uq",
            unique=True,
        ),
        IndexModel(
            (
                ("organization_id", ASCENDING),
                ("status", ASCENDING),
                ("created_at", ASCENDING),
            ),
            name="organization_invitations_org_status_created",
        ),
        IndexModel(
            (("expires_at", ASCENDING),),
            name="organization_invitations_expires_ttl",
            expireAfterSeconds=0,
            partialFilterExpression={"status": "pending"},
        ),
    ],
    OUTBOX: [
        IndexModel(
            [("invitation_id", 1), ("generation", 1)],
            unique=True,
            name="invitation_generation_uq",
        ),
        IndexModel(
            (("delivery_id", ASCENDING),),
            name="organization_invitation_outbox_delivery_uq",
            unique=True,
        ),
        IndexModel(
            (("status", ASCENDING), ("available_at", ASCENDING)),
            name="organization_invitation_outbox_status_available",
        ),
    ],
}


class MigrationConflict(ValueError):
    """Contains only fixed schema identifiers, never database contents."""


@dataclass(frozen=True)
class Plan:
    version: int
    create: tuple[str, ...]
    missing: tuple[str, ...]


def _same(actual: object, expected: object) -> bool:
    # Preserve BSON types (in particular true vs 1) but ignore object field order.
    return dumps(actual, sort_keys=True) == dumps(expected, sort_keys=True)


def _check_index(actual: dict[str, Any], expected: dict[str, Any], label: str) -> None:
    fields = dict(actual)
    fields.pop("v", None)
    keys = list(fields.pop("key", {}).items())
    if not _same(keys, list(expected["key"].items())) or not _same(
        fields, {k: v for k, v in expected.items() if k != "key"}
    ):
        raise MigrationConflict(f"Conflicting index on {label}")


async def _version(database: Database) -> int:
    record = await database[SCHEMA_VERSION_COLLECTION].find_one(
        {"_id": SCHEMA_KEY}, {"version": 1}
    )
    version = record.get("version") if record else None
    if type(version) is not int or version not in (7, 8):
        raise MigrationConflict("Expected an existing V7 or verified V8 database")
    return version


async def _metadata(database: Database, names: list[str]) -> dict[str, Any]:
    # Some Atlas deployments reject listCollections filters. Keep full options
    # for validator checks, retaining only exact migration target names.
    cursor = await database.list_collections()
    return {item["name"]: item async for item in cursor if item["name"] in names}


async def inspect_v8(database: Database) -> Plan:
    version = await _version(database)
    names = [IDEMPOTENCY_COLLECTION, *VALIDATORS]
    existing = await _metadata(database, names)
    create = []
    missing: list[str] = []
    for name in names:
        is_v7 = name == IDEMPOTENCY_COLLECTION
        if name not in existing:
            if is_v7 or version == 8:
                raise MigrationConflict(f"Missing required collection {name}")
            create.append(name)
            missing.extend(str(i.document["name"]) for i in INDEXES[name])
            continue
        item = existing[name]
        validator = IDEMPOTENCY_VALIDATOR if is_v7 else VALIDATORS[name]
        expected_options = {
            "validator": validator,
            "validationLevel": "strict",
            "validationAction": "error",
        }
        if item["type"] != "collection" or not _same(item["options"], expected_options):
            raise MigrationConflict(f"Conflicting validator or options on {name}")
        indexes = {
            i["name"]: dict(i) async for i in await database[name].list_indexes()
        }
        if is_v7:
            if IDEMPOTENCY_INDEX not in indexes:
                raise MigrationConflict("Missing V7 idempotency index")
            _check_index(
                indexes[IDEMPOTENCY_INDEX],
                {
                    "name": IDEMPOTENCY_INDEX,
                    "key": {"actor_user_id": 1, "idempotency_key": 1},
                    "unique": True,
                },
                name,
            )
            continue
        if version == 7 and await database[name].find_one({}, {"_id": 1}) is not None:
            raise MigrationConflict(f"Unexpected data in {name} before V8")
        _check_index(indexes.pop("_id_", {}), {"name": "_id_", "key": {"_id": 1}}, name)
        for model in INDEXES[name]:
            spec = dict(model.document)
            index = str(spec["name"])
            if index not in indexes:
                if version == 8:
                    raise MigrationConflict(f"Missing required index {index}")
                missing.append(index)
            else:
                _check_index(indexes.pop(index), spec, index)
        if indexes:
            raise MigrationConflict(f"Unexpected index on {name}")
    return Plan(version, tuple(create), tuple(missing))


async def migrate_v8(database: Database) -> None:
    plan = await inspect_v8(database)
    if plan.version == 8:
        return
    for name in plan.create:
        # Replace PyMongo's implicit filtered existence query with the same
        # unfiltered check immediately before creation.
        if await _metadata(database, [name]):
            raise MigrationConflict(f"Collection appeared after preflight: {name}")
        await database.create_collection(
            name,
            check_exists=False,
            validator=VALIDATORS[name],
            validationLevel="strict",
            validationAction="error",
        )
    for name, models in INDEXES.items():
        pending = [model for model in models if model.document["name"] in plan.missing]
        if pending:
            await database[name].create_indexes(pending)
    # DDL is not atomic. Never advance the marker until all definitions match.
    if await inspect_v8(database) != Plan(7, (), ()):
        raise MigrationConflict("Incomplete V8 schema or concurrent migration")
    result = await database[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY, "version": 7}, {"$set": {"version": 8}}
    )
    if result.modified_count != 1 or await inspect_v8(database) != Plan(8, (), ()):
        raise MigrationConflict("V8 verification failed; inspect before retrying")
