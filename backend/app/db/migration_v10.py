from __future__ import annotations

import re
from dataclasses import dataclass

from pymongo import IndexModel

from app.db.migration_v8 import MigrationConflict, _metadata, _same
from app.db.migration_v9 import SCHEMA_KEY, SCHEMA_VERSION_COLLECTION
from app.db.migration_v9 import V9_COLLECTIONS as V9_REQUIRED
from app.db.repository import Database

V10_COLLECTIONS = (
    "knowledge_sources",
    "knowledge_revisions",
    "knowledge_chunks",
)


@dataclass(frozen=True)
class PlanV10:
    version: int
    create: tuple[str, ...]
    missing_indexes: tuple[str, ...]


def validate_name(name: str) -> None:
    if not re.fullmatch(
        r"opv_(?:v10_rehearse_[0-9a-f]{32}|v10_restore_[0-9a-f]{32}|local_rs_test_[0-9a-f]{12})",
        name,
    ):
        raise MigrationConflict("Expected an explicit disposable V10 test name")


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


def knowledge_validators() -> dict[str, dict[str, object]]:
    common = {
        "bsonType": "object",
        "required": ["_id", "organization_id", "created_at"],
        "properties": {
            "_id": {"bsonType": "objectId"},
            "organization_id": {"bsonType": "string"},
            "created_at": {"bsonType": "date"},
        },
        "additionalProperties": True,
    }
    sources = {
        **common,
        "required": [
            "_id",
            "organization_id",
            "source_id",
            "approved",
            "created_at",
        ],
    }
    revisions = {
        **common,
        "required": [
            "_id",
            "organization_id",
            "source_id",
            "revision",
            "content_hash",
            "text",
            "created_at",
        ],
    }
    chunks = {
        **common,
        "required": [
            "_id",
            "organization_id",
            "source_id",
            "revision_id",
            "ordinal",
            "text",
            "created_at",
        ],
    }
    return dict(zip(V10_COLLECTIONS, (sources, revisions, chunks), strict=True))


def _unique(name: str, *keys: str) -> IndexModel:
    return IndexModel([(key, 1) for key in keys], name=name, unique=True)


INDEXES = {
    "knowledge_sources": [
        _unique("knowledge_sources_org_source_uq", "organization_id", "source_id")
    ],
    "knowledge_revisions": [
        _unique(
            "knowledge_revisions_org_source_revision_uq",
            "organization_id",
            "source_id",
            "revision",
        ),
        _unique(
            "knowledge_revisions_org_source_hash_uq",
            "organization_id",
            "source_id",
            "content_hash",
        ),
    ],
    "knowledge_chunks": [
        _unique(
            "knowledge_chunks_revision_ordinal_uq",
            "revision_id",
            "ordinal",
        )
    ],
}


async def inspect_v10(database: Database, *, atlas: bool = False) -> PlanV10:
    await _local_primary(database, atlas=atlas)
    marker = await database[SCHEMA_VERSION_COLLECTION].find_one(
        {"_id": SCHEMA_KEY}, {"version": 1, "v10_migration": 1}
    )
    version = (marker or {}).get("version")
    if type(version) is not int or version not in (9, 10):
        raise MigrationConflict("Expected V9 or V10")
    names = set(await database.list_collection_names())
    missing_v9 = set(V9_REQUIRED) - names
    if missing_v9:
        raise MigrationConflict("V9 collections are required")
    create = tuple(name for name in V10_COLLECTIONS if name not in names)
    validators = knowledge_validators()
    existing_metadata = await _metadata(database, list(V10_COLLECTIONS))
    for name in V10_COLLECTIONS:
        if name not in existing_metadata:
            continue
        options = existing_metadata[name].get("options", {})
        expected = {
            "validator": {"$jsonSchema": validators[name]},
            "validationLevel": "strict",
            "validationAction": "error",
        }
        if not _same(options, expected):
            raise MigrationConflict(f"Conflicting V10 collection options on {name}")
    if version == 10 and create:
        raise MigrationConflict("V10 marker without V10 collections")
    missing_indexes: list[str] = []
    for name, models in INDEXES.items():
        if name not in names:
            continue
        actual = {
            item["name"]: dict(item)
            async for item in await database[name].list_indexes()
        }
        for model in models:
            label = str(model.document["name"])
            if label not in actual:
                missing_indexes.append(label)
            else:
                expected_key = {
                    key: direction for key, direction in model.document["key"].items()
                }
                actual_item = actual[label]
                if (
                    actual_item.get("key") != expected_key
                    or actual_item.get("unique") is not True
                ):
                    raise MigrationConflict(f"Conflicting V10 index {label}")
    if version == 9 and not create and not missing_indexes:
        if (marker or {}).get("v10_migration") != "in_progress":
            raise MigrationConflict("Complete V10 schema at V9 marker is ambiguous")
    if version == 10 and (create or missing_indexes):
        raise MigrationConflict("V10 marker without complete V10 schema")
    return PlanV10(version, create, tuple(missing_indexes))


async def migrate_v10(
    database: Database, *, confirm_target: str, atlas: bool = False
) -> None:
    if confirm_target != database.name:
        raise MigrationConflict("Explicit database confirmation required")
    plan = await inspect_v10(database, atlas=atlas)
    if plan.version == 10:
        return
    await database[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY, "version": 9},
        {"$set": {"v10_migration": "in_progress"}},
    )
    plan = await inspect_v10(database, atlas=atlas)
    validators = knowledge_validators()
    for name in plan.create:
        if await _metadata(database, [name]):
            continue
        await database.create_collection(
            name,
            check_exists=False,
            validator={"$jsonSchema": validators[name]},
            validationLevel="strict",
            validationAction="error",
        )
    for name, models in INDEXES.items():
        if name in await database.list_collection_names():
            await database[name].create_indexes(models)
    completed = await inspect_v10(database, atlas=atlas)
    if completed != PlanV10(9, (), ()) or completed.create or completed.missing_indexes:
        raise MigrationConflict("V10 collections or indexes incomplete")
    result = await database[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY, "version": 9},
        {"$set": {"version": 10}, "$unset": {"v10_migration": ""}},
    )
    if result.modified_count != 1:
        raise MigrationConflict("V10 marker update failed")
    if await inspect_v10(database, atlas=atlas) != PlanV10(10, (), ()):
        raise MigrationConflict("V10 verification failed")
