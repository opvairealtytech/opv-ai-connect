from __future__ import annotations

import re
from typing import Any

from pymongo import IndexModel

from app.db.initialization import COLLECTION_VALIDATORS, INDEX_DEFINITIONS
from app.db.migration_v7 import (
    IDEMPOTENCY_COLLECTION,
    IDEMPOTENCY_INDEX,
    IDEMPOTENCY_VALIDATOR,
)
from app.db.migration_v8 import INDEXES as V8_INDEXES
from app.db.migration_v8 import VALIDATORS as V8_VALIDATORS
from app.db.migration_v8 import (
    MigrationConflict,
    Plan,
    _check_index,
    _metadata,
    _same,
)
from app.db.repository import Database

SCHEMA_VERSION_COLLECTION = "opv_schema_versions"
SCHEMA_KEY = "opv-ai-connect"
V9_COLLECTIONS = (
    "agent_definitions",
    "agent_versions",
    "agent_create_requests",
    "agent_publish_requests",
)


def _object_id_required() -> dict[str, object]:
    return {"bsonType": "objectId"}


def agent_validators() -> dict[str, dict[str, object]]:
    common = {
        "bsonType": "object",
        "required": ["_id", "organization_id", "created_at"],
        "properties": {
            "_id": _object_id_required(),
            "organization_id": _object_id_required(),
            "created_at": {"bsonType": "date"},
        },
        "additionalProperties": True,
    }
    definitions = {
        **common,
        "required": [
            "_id",
            "organization_id",
            "normalized_name",
            "draft",
            "revision",
            "status",
            "created_at",
            "updated_at",
        ],
    }
    versions = {
        **common,
        "required": [
            "_id",
            "organization_id",
            "agent_id",
            "ordinal",
            "configuration_hash",
            "configuration",
            "published_at",
        ],
    }
    return {
        "agent_definitions": definitions,
        "agent_versions": versions,
        "agent_create_requests": common,
        "agent_publish_requests": common,
    }


def _unique(name: str, *keys: str) -> IndexModel:
    return IndexModel([(key, 1) for key in keys], name=name, unique=True)


INDEXES = {
    "agent_definitions": [
        _unique("agent_definitions_org_name_uq", "organization_id", "normalized_name")
    ],
    "agent_versions": [
        _unique(
            "agent_versions_org_agent_ordinal_uq",
            "organization_id",
            "agent_id",
            "ordinal",
        ),
        _unique(
            "agent_versions_org_agent_hash_uq",
            "organization_id",
            "agent_id",
            "configuration_hash",
        ),
    ],
    "agent_create_requests": [
        _unique(
            "agent_create_idempotency_uq",
            "organization_id",
            "actor_user_id",
            "operation",
            "idempotency_key",
        )
    ],
    "agent_publish_requests": [
        _unique(
            "agent_publish_idempotency_uq",
            "organization_id",
            "actor_user_id",
            "agent_id",
            "operation",
            "idempotency_key",
        )
    ],
}


async def runtime_v9_state(database: Database) -> dict[str, object]:
    """Runtime does not require inspection privileges on any index."""
    marker = await database[SCHEMA_VERSION_COLLECTION].find_one(
        {"_id": SCHEMA_KEY}, {"version": 1}
    )
    names = set(await database.list_collection_names())
    return {
        "missing": [n for n in V9_COLLECTIONS if n not in names],
        "version": (marker or {}).get("version"),
    }


def validate_name(name: str) -> None:
    if not re.fullmatch(
        r"opv_(?:v9_rehearse_[0-9a-f]{32}|v9_restore_[0-9a-f]{32}|local_rs_test_[0-9a-f]{12})",
        name,
    ):
        raise MigrationConflict("Expected an explicit disposable V9 test name")


async def _local_primary(database: Database, *, atlas: bool = False) -> None:
    if atlas:
        return
    validate_name(database.name)
    client = database.client
    # PyMongo's public address property performs server selection. Check the
    # pinned driver's configured seeds first, before issuing any command.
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


def _legacy_indexes() -> dict[str, list[IndexModel]]:
    result: dict[str, list[IndexModel]] = {name: [] for name in COLLECTION_VALIDATORS}
    for definition in INDEX_DEFINITIONS:
        options: dict[str, Any] = {}
        if definition.unique:
            options["unique"] = True
        if definition.expire_after_seconds is not None:
            options["expireAfterSeconds"] = definition.expire_after_seconds
        if definition.partial_filter_expression is not None:
            options["partialFilterExpression"] = definition.partial_filter_expression
        result[definition.collection].append(
            IndexModel(list(definition.keys), name=definition.name, **options)
        )
    result[IDEMPOTENCY_COLLECTION] = [
        _unique(IDEMPOTENCY_INDEX, "actor_user_id", "idempotency_key")
    ]
    result.update(V8_INDEXES)
    result[SCHEMA_VERSION_COLLECTION] = []
    return result


def _options(validator: object) -> dict[str, object]:
    return {
        "validator": validator,
        "validationLevel": "strict",
        "validationAction": "error",
    }


async def inspect_v9(database: Database, *, atlas: bool = False) -> Plan:
    """Full, read-only migration preflight. Never invoked by API requests."""
    await _local_primary(database, atlas=atlas)
    marker = await database[SCHEMA_VERSION_COLLECTION].find_one(
        {"_id": SCHEMA_KEY}, {"version": 1}
    )
    version = marker.get("version") if marker else None
    if type(version) is not int or version not in (8, 9):
        raise MigrationConflict("Expected V8 or V9")
    validators = {
        **COLLECTION_VALIDATORS,
        IDEMPOTENCY_COLLECTION: IDEMPOTENCY_VALIDATOR,
        **V8_VALIDATORS,
        **{k: {"$jsonSchema": v} for k, v in agent_validators().items()},
    }
    indexes = {**_legacy_indexes(), **INDEXES}
    existing = await _metadata(database, list(indexes))
    create = []
    missing: list[str] = []
    for name, models in indexes.items():
        pending = version == 8 and name in V9_COLLECTIONS
        if name not in existing:
            if not pending:
                raise MigrationConflict(f"Missing required collection {name}")
            create.append(name)
            missing.extend(str(m.document["name"]) for m in models)
            continue
        item = existing[name]
        expected = (
            {} if name == SCHEMA_VERSION_COLLECTION else _options(validators[name])
        )
        if item["type"] != "collection" or not _same(item["options"], expected):
            raise MigrationConflict(f"Conflicting collection options on {name}")
        if pending and await database[name].find_one({}, {"_id": 1}) is not None:
            raise MigrationConflict(f"Unexpected data before V9 in {name}")
        actual = {i["name"]: dict(i) async for i in await database[name].list_indexes()}
        _check_index(actual.pop("_id_", {}), {"name": "_id_", "key": {"_id": 1}}, name)
        for model in models:
            spec = dict(model.document)
            label = str(spec["name"])
            if label in actual:
                _check_index(actual.pop(label), spec, label)
            elif pending:
                missing.append(label)
            else:
                raise MigrationConflict(f"Missing required index {label}")
        if actual:
            raise MigrationConflict(f"Unexpected index on {name}")
    return Plan(version, tuple(create), tuple(missing))


async def migrate_v9(
    database: Database, *, confirm_target: str, atlas: bool = False
) -> None:
    if confirm_target != database.name:
        raise MigrationConflict("Explicit database confirmation required")
    plan = await inspect_v9(database, atlas=atlas)
    if plan.version == 9:
        return
    for name in plan.create:
        if await _metadata(database, [name]):
            raise MigrationConflict(f"Collection appeared after preflight: {name}")
        await database.create_collection(
            name,
            check_exists=False,
            validator={"$jsonSchema": agent_validators()[name]},
            validationLevel="strict",
            validationAction="error",
        )
    for name, models in INDEXES.items():
        pending = [m for m in models if m.document["name"] in plan.missing]
        if pending:
            await database[name].create_indexes(pending)
    if await inspect_v9(database, atlas=atlas) != Plan(8, (), ()):
        raise MigrationConflict("Incomplete V9 schema or concurrent migration")
    result = await database[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY, "version": 8}, {"$set": {"version": 9}}
    )
    if result.modified_count != 1 or await inspect_v9(database, atlas=atlas) != Plan(
        9, (), ()
    ):
        raise MigrationConflict("V9 verification failed. Inspect before retrying.")
