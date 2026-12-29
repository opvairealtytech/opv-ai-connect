from __future__ import annotations

from pymongo import ASCENDING, IndexModel
from pymongo.errors import PyMongoError

from app.db.base import utc_now
from app.db.exceptions import MigrationOperationError
from app.db.repository import Database

SCHEMA_VERSION = 7
SCHEMA_VERSION_COLLECTION = "opv_schema_versions"
SCHEMA_KEY = "opv-ai-connect"
IDEMPOTENCY_COLLECTION = "organization_creation_requests"
IDEMPOTENCY_INDEX = "organization_creation_requests_actor_key_uq"

IDEMPOTENCY_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "additionalProperties": False,
        "required": [
            "_id",
            "actor_user_id",
            "idempotency_key",
            "payload_hash",
            "organization_id",
            "created_at",
        ],
        "properties": {
            "_id": {"bsonType": "objectId"},
            "actor_user_id": {"bsonType": "objectId"},
            "idempotency_key": {
                "bsonType": "string",
                "minLength": 1,
                "maxLength": 128,
            },
            "payload_hash": {
                "bsonType": "string",
                "pattern": "^[0-9a-f]{64}$",
            },
            "organization_id": {"bsonType": "objectId"},
            "created_at": {"bsonType": "date"},
        },
    }
}


def migration_plan_v7() -> tuple[str, ...]:
    return (
        "Apply schema version 7 without rewriting applied V6 history.",
        "Ensure organization_creation_requests with strict validation.",
        "Ensure organization_creation_requests_actor_key_uq.",
        "Record version 7 in opv_schema_versions.",
    )


def _migration_error(
    exc: PyMongoError,
    *,
    operation: str,
    collection: str,
) -> MigrationOperationError:
    code_name = getattr(exc, "code_name", None)
    if not isinstance(code_name, str):
        details = getattr(exc, "details", None)
        if isinstance(details, dict):
            candidate = details.get("codeName")
            if isinstance(candidate, str):
                code_name = candidate
    return MigrationOperationError(
        operation=operation,
        collection=collection,
        index_name=None,
        error_code=getattr(exc, "code", None)
        if isinstance(getattr(exc, "code", None), int)
        else None,
        error_code_name=code_name,
        message=getattr(exc, "_message", None) or str(exc),
    )


async def migrate_v7(database: Database) -> None:
    record = await database[SCHEMA_VERSION_COLLECTION].find_one({"_id": SCHEMA_KEY})
    if record:
        version = record.get("version")
        if type(version) is not int:
            raise ValueError("Invalid schema version")
        if version > SCHEMA_VERSION:
            return
    existing = set(await database.list_collection_names())
    try:
        if IDEMPOTENCY_COLLECTION in existing:
            await database.command(
                {
                    "collMod": IDEMPOTENCY_COLLECTION,
                    "validator": IDEMPOTENCY_VALIDATOR,
                    "validationLevel": "strict",
                    "validationAction": "error",
                }
            )
        else:
            await database.create_collection(
                IDEMPOTENCY_COLLECTION,
                validator=IDEMPOTENCY_VALIDATOR,
                validationLevel="strict",
                validationAction="error",
            )
        await database[IDEMPOTENCY_COLLECTION].create_indexes(
            [
                IndexModel(
                    (("actor_user_id", ASCENDING), ("idempotency_key", ASCENDING)),
                    name=IDEMPOTENCY_INDEX,
                    unique=True,
                )
            ]
        )
        await database[SCHEMA_VERSION_COLLECTION].update_one(
            {"_id": SCHEMA_KEY},
            {
                "$max": {"version": SCHEMA_VERSION},
                "$setOnInsert": {"applied_at": utc_now()},
            },
            upsert=True,
        )
    except PyMongoError as exc:
        raise _migration_error(
            exc,
            operation="apply organization V7 migration",
            collection=IDEMPOTENCY_COLLECTION,
        ) from None
