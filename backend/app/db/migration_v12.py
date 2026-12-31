from __future__ import annotations

import re
from dataclasses import dataclass

from pymongo import ASCENDING, IndexModel

from app.db.base import utc_now
from app.db.initialization import COLLECTION_VALIDATORS
from app.db.migration_v8 import MigrationConflict, _metadata, _same
from app.db.migration_v9 import SCHEMA_KEY, SCHEMA_VERSION_COLLECTION
from app.db.migration_v10 import V10_COLLECTIONS as V10_REQUIRED
from app.db.migration_v11 import V11_WEBHOOK_COLLECTION
from app.db.repository import Database
from app.modules.roles.models import RoleName
from app.modules.roles.templates import DEFAULT_ROLE_TEMPLATES

SCHEMA_VERSION = 12
V12_JOBS_COLLECTION = "knowledge_ingestion_jobs"

_NULLABLE_DATE = {"bsonType": ["date", "null"]}
_NULLABLE_STRING = {"bsonType": ["string", "null"]}


def jobs_validator() -> dict[str, object]:
    return {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "organization_id",
                "actor_user_id",
                "source_id",
                "source_type",
                "idempotency_key",
                "status",
                "approved",
                "attempts",
                "available_at",
                "origin",
                "chunk_count",
                "created_at",
                "updated_at",
            ],
            "properties": {
                "_id": {"bsonType": "objectId"},
                "organization_id": {
                    "bsonType": "string",
                    "minLength": 1,
                    "maxLength": 64,
                },
                "actor_user_id": {"bsonType": "objectId"},
                "source_id": {
                    "bsonType": "string",
                    "minLength": 1,
                    "maxLength": 64,
                },
                "source_type": {
                    "bsonType": "string",
                    "enum": [
                        "website_page",
                        "website_crawl",
                        "pdf",
                        "docx",
                        "text",
                        "markdown",
                        "manual",
                        "faq",
                    ],
                },
                "idempotency_key": {
                    "bsonType": "string",
                    "minLength": 1,
                    "maxLength": 128,
                },
                "status": {
                    "bsonType": "string",
                    "enum": [
                        "queued",
                        "processing",
                        "completed",
                        "failed",
                        "ocr_required",
                    ],
                },
                "approved": {"bsonType": "bool"},
                "attempts": {"bsonType": ["int", "long"], "minimum": 0, "maximum": 3},
                "available_at": {"bsonType": "date"},
                "lease_until": _NULLABLE_DATE,
                "lease_token": _NULLABLE_STRING,
                "blob_key": _NULLABLE_STRING,
                "content_sha256": {
                    "bsonType": ["string", "null"],
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "origin": {"bsonType": "string", "minLength": 1, "maxLength": 2048},
                "title": _NULLABLE_STRING,
                "revision_id": {"bsonType": ["objectId", "null"]},
                "chunk_count": {"bsonType": ["int", "long"], "minimum": 0},
                "error_code": _NULLABLE_STRING,
                "expires_at": _NULLABLE_DATE,
                "created_at": {"bsonType": "date"},
                "updated_at": {"bsonType": "date"},
            },
            "additionalProperties": False,
        }
    }


def jobs_indexes() -> list[IndexModel]:
    return [
        IndexModel(
            [
                ("organization_id", ASCENDING),
                ("status", ASCENDING),
                ("available_at", ASCENDING),
            ],
            name="knowledge_ingestion_jobs_org_status_avail",
        ),
        IndexModel(
            [("organization_id", ASCENDING), ("idempotency_key", ASCENDING)],
            name="knowledge_ingestion_jobs_org_idempotency_uq",
            unique=True,
        ),
        IndexModel(
            [("expires_at", ASCENDING)],
            name="knowledge_ingestion_jobs_expires_ttl",
            expireAfterSeconds=0,
        ),
    ]


def roles_validator() -> dict[str, object]:
    return dict(COLLECTION_VALIDATORS["roles"])


@dataclass(frozen=True)
class PlanV12:
    version: int
    create_collections: tuple[str, ...]
    missing_indexes: tuple[str, ...]
    update_roles_validator: bool
    backfill_system_roles: tuple[str, ...]


def validate_name(name: str) -> None:
    if not re.fullmatch(
        r"opv_(?:v12_rehearse_[0-9a-f]{32}|v12_restore_[0-9a-f]{32}|local_rs_test_[0-9a-f]{12})",
        name,
    ):
        raise MigrationConflict("Expected an explicit disposable V12 test name")


async def _local_primary(database: Database, *, atlas: bool = False) -> None:
    if atlas:
        return
    validate_name(database.name)
    client = database.client
    seeds = set(client._topology_settings.seeds)
    if (
        client.options.direct_connection is not True
        or client.options.replica_set_name != "rs0"
        or len(seeds) != 1
        or not seeds
        <= {("127.0.0.1", 27017), ("127.0.0.1", 27018), ("127.0.0.1", 27019)}
    ):
        raise MigrationConflict("Expected direct loopback rs0")
    hello = await database.command("hello")
    if (
        hello.get("setName") != "rs0"
        or hello.get("isWritablePrimary") is not True
        or hello.get("hosts") not in (["127.0.0.1:27017"], ["127.0.0.1:27019"])
        or hello.get("passives")
        or hello.get("arbiters")
    ):
        raise MigrationConflict("Expected a single local rs0 primary")


def _strict_options(validator: dict[str, object]) -> dict[str, object]:
    return {
        "validator": validator,
        "validationLevel": "strict",
        "validationAction": "error",
    }


def _knowledge_grants_by_role() -> dict[str, tuple[str, ...]]:
    grants: dict[str, tuple[str, ...]] = {}
    for tpl in DEFAULT_ROLE_TEMPLATES:
        kb_perms = tuple(
            sorted(p for p in tpl.permissions if p.startswith("knowledge."))
        )
        if kb_perms:
            grants[tpl.name.value.casefold()] = kb_perms
    return grants


async def _missing_system_role_backfills(database: Database) -> tuple[str, ...]:
    grants = _knowledge_grants_by_role()
    missing_roles: list[str] = []
    for norm_name, expected_perms in grants.items():
        count = await database["roles"].count_documents(
            {
                "is_system_role": True,
                "normalized_name": norm_name,
                "permissions": {"$not": {"$all": list(expected_perms)}},
            }
        )
        if count > 0:
            missing_roles.append(norm_name)
    return tuple(sorted(missing_roles))


async def inspect_v12(database: Database, *, atlas: bool = False) -> PlanV12:
    """Full, read-only V12 preflight. Never invoked by API requests."""
    await _local_primary(database, atlas=atlas)
    marker = await database[SCHEMA_VERSION_COLLECTION].find_one(
        {"_id": SCHEMA_KEY}, {"version": 1, "v12_migration": 1}
    )
    version = (marker or {}).get("version")
    if type(version) is not int or version not in (11, 12):
        raise MigrationConflict("Expected V11 or V12")

    names = set(await database.list_collection_names())
    required_existing = set(V10_REQUIRED) | {V11_WEBHOOK_COLLECTION, "roles"}
    if required_existing - names:
        raise MigrationConflict("V11 collections and roles are required")

    target_collections = [V12_JOBS_COLLECTION, "roles"]
    existing_metadata = await _metadata(database, target_collections)

    create_collections: list[str] = []
    missing_indexes: list[str] = []
    models = jobs_indexes()
    validator = jobs_validator()

    if V12_JOBS_COLLECTION not in existing_metadata:
        create_collections.append(V12_JOBS_COLLECTION)
        missing_indexes.extend(str(m.document["name"]) for m in models)
    else:
        job_opts = existing_metadata[V12_JOBS_COLLECTION].get("options", {})
        if not _same(job_opts, _strict_options(validator)):
            raise MigrationConflict(
                f"Conflicting V12 collection options on {V12_JOBS_COLLECTION}"
            )
        actual_indexes = {
            item["name"]: dict(item)
            async for item in await database[V12_JOBS_COLLECTION].list_indexes()
        }
        for model in models:
            label = str(model.document["name"])
            if label not in actual_indexes:
                missing_indexes.append(label)
                continue
            actual_item = actual_indexes[label]
            expected_key = {k: v for k, v in model.document["key"].items()}
            if actual_item.get("key") != expected_key:
                raise MigrationConflict(f"Conflicting V12 index {label}")
            if bool(model.document.get("unique")) != bool(actual_item.get("unique")):
                raise MigrationConflict(f"Conflicting V12 index uniqueness {label}")
            if model.document.get("expireAfterSeconds") != actual_item.get(
                "expireAfterSeconds"
            ):
                raise MigrationConflict(f"Conflicting V12 index TTL {label}")

    roles_opts = existing_metadata["roles"].get("options", {})
    update_roles_validator = not _same(roles_opts, _strict_options(roles_validator()))
    backfill_roles = await _missing_system_role_backfills(database)

    if version == 12 and (
        create_collections or missing_indexes or update_roles_validator
    ):
        raise MigrationConflict("V12 marker without complete V12 schema")

    return PlanV12(
        version=version,
        create_collections=tuple(create_collections),
        missing_indexes=tuple(missing_indexes),
        update_roles_validator=update_roles_validator,
        backfill_system_roles=backfill_roles,
    )


async def migrate_v12(
    database: Database, *, confirm_target: str, atlas: bool = False
) -> None:
    if confirm_target != database.name:
        raise MigrationConflict("Explicit database confirmation required")
    plan = await inspect_v12(database, atlas=atlas)
    if plan.version == SCHEMA_VERSION and not plan.backfill_system_roles:
        return

    if plan.version == 11:
        await database[SCHEMA_VERSION_COLLECTION].update_one(
            {"_id": SCHEMA_KEY, "version": 11},
            {"$set": {"v12_migration": "in_progress"}},
        )
        plan = await inspect_v12(database, atlas=atlas)

    if V12_JOBS_COLLECTION in plan.create_collections:
        if not await _metadata(database, [V12_JOBS_COLLECTION]):
            await database.create_collection(
                V12_JOBS_COLLECTION,
                check_exists=False,
                validator=jobs_validator(),
                validationLevel="strict",
                validationAction="error",
            )

    if plan.missing_indexes:
        await database[V12_JOBS_COLLECTION].create_indexes(jobs_indexes())

    if plan.update_roles_validator:
        await database.command(
            {
                "collMod": "roles",
                "validator": roles_validator(),
                "validationLevel": "strict",
                "validationAction": "error",
            }
        )

    # Guarded system-role-only backfill: custom roles (is_system_role=False)
    # are never modified.
    grants = _knowledge_grants_by_role()
    now = utc_now()
    for norm_name in plan.backfill_system_roles:
        if norm_name not in {r.value.casefold() for r in RoleName}:
            continue
        await database["roles"].update_many(
            {"is_system_role": True, "normalized_name": norm_name},
            {
                "$addToSet": {"permissions": {"$each": list(grants[norm_name])}},
                "$set": {"updated_at": now},
            },
        )

    completed = await inspect_v12(database, atlas=atlas)
    if (
        completed.create_collections
        or completed.missing_indexes
        or completed.update_roles_validator
        or completed.backfill_system_roles
    ):
        raise MigrationConflict(
            "V12 collections, indexes, validators, or system roles incomplete"
        )

    if completed.version == 11:
        result = await database[SCHEMA_VERSION_COLLECTION].update_one(
            {"_id": SCHEMA_KEY, "version": 11},
            {"$set": {"version": SCHEMA_VERSION}, "$unset": {"v12_migration": ""}},
        )
        if result.modified_count != 1:
            raise MigrationConflict("V12 marker update failed")

    final_plan = await inspect_v12(database, atlas=atlas)
    if final_plan != PlanV12(SCHEMA_VERSION, (), (), False, ()):
        raise MigrationConflict("V12 verification failed")
