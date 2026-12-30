from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pymongo import IndexModel

from app.db.initialization import COLLECTION_VALIDATORS, INDEX_DEFINITIONS
from app.db.migration_v8 import VALIDATORS as V8_VALIDATORS
from app.db.migration_v8 import MigrationConflict, _metadata, _same
from app.db.migration_v9 import SCHEMA_KEY, SCHEMA_VERSION_COLLECTION
from app.db.migration_v9 import V9_COLLECTIONS as V9_REQUIRED
from app.db.migration_v10 import V10_COLLECTIONS as V10_REQUIRED
from app.db.migration_v10 import _local_primary as _v10_local_primary
from app.db.repository import Database

SCHEMA_VERSION = 11
V11_WEBHOOK_COLLECTION = "provider_webhook_events"
V11_OUTBOX_COLLECTIONS = (
    "auth_otp_delivery_outbox",
    "notification_outbox",
    "organization_invitation_outbox",
)


@dataclass(frozen=True)
class PlanV11:
    version: int
    create_collections: tuple[str, ...]
    missing_indexes: tuple[str, ...]
    update_validators: tuple[str, ...]


def validate_name(name: str) -> None:
    if not re.fullmatch(
        r"opv_(?:v11_rehearse_[0-9a-f]{32}|v11_restore_[0-9a-f]{32}|local_rs_test_[0-9a-f]{12})",
        name,
    ):
        raise MigrationConflict("Expected an explicit disposable V11 test name")


async def _local_primary(database: Database, *, atlas: bool = False) -> None:
    if atlas:
        return
    validate_name(database.name)
    # Reuse the V10 direct-loopback rs0 primary guard after validating V11 naming.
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


_ = _v10_local_primary


def webhook_validator() -> dict[str, object]:
    return dict(COLLECTION_VALIDATORS[V11_WEBHOOK_COLLECTION])


def outbox_validators() -> dict[str, dict[str, object]]:
    return {
        "auth_otp_delivery_outbox": dict(
            COLLECTION_VALIDATORS["auth_otp_delivery_outbox"]
        ),
        "notification_outbox": dict(COLLECTION_VALIDATORS["notification_outbox"]),
        "organization_invitation_outbox": dict(
            V8_VALIDATORS["organization_invitation_outbox"]
        ),
    }


def webhook_indexes() -> list[IndexModel]:
    models: list[IndexModel] = []
    for definition in INDEX_DEFINITIONS:
        if definition.collection != V11_WEBHOOK_COLLECTION:
            continue
        options: dict[str, Any] = {}
        if definition.unique:
            options["unique"] = True
        if definition.expire_after_seconds is not None:
            options["expireAfterSeconds"] = definition.expire_after_seconds
        if definition.partial_filter_expression is not None:
            options["partialFilterExpression"] = definition.partial_filter_expression
        models.append(
            IndexModel(list(definition.keys), name=definition.name, **options)
        )
    return models


def _strict_options(validator: dict[str, object]) -> dict[str, object]:
    return {
        "validator": validator,
        "validationLevel": "strict",
        "validationAction": "error",
    }


async def inspect_v11(database: Database, *, atlas: bool = False) -> PlanV11:
    """Full, read-only V11 preflight. Never invoked by API requests."""
    await _local_primary(database, atlas=atlas)
    marker = await database[SCHEMA_VERSION_COLLECTION].find_one(
        {"_id": SCHEMA_KEY}, {"version": 1, "v11_migration": 1}
    )
    version = (marker or {}).get("version")
    if type(version) is not int or version not in (10, 11):
        raise MigrationConflict("Expected V10 or V11")

    names = set(await database.list_collection_names())
    required_existing = (
        set(V9_REQUIRED) | set(V10_REQUIRED) | set(V11_OUTBOX_COLLECTIONS)
    )
    if required_existing - names:
        raise MigrationConflict("V10 collections and outboxes are required")

    target_collections = [V11_WEBHOOK_COLLECTION, *V11_OUTBOX_COLLECTIONS]
    existing_metadata = await _metadata(database, target_collections)

    create_collections: list[str] = []
    missing_indexes: list[str] = []
    models = webhook_indexes()
    wh_validator = webhook_validator()

    if V11_WEBHOOK_COLLECTION not in existing_metadata:
        create_collections.append(V11_WEBHOOK_COLLECTION)
        missing_indexes.extend(str(m.document["name"]) for m in models)
    else:
        wh_options = existing_metadata[V11_WEBHOOK_COLLECTION].get("options", {})
        if not _same(wh_options, _strict_options(wh_validator)):
            raise MigrationConflict(
                f"Conflicting V11 collection options on {V11_WEBHOOK_COLLECTION}"
            )
        actual_indexes = {
            item["name"]: dict(item)
            async for item in await database[V11_WEBHOOK_COLLECTION].list_indexes()
        }
        for model in models:
            label = str(model.document["name"])
            if label not in actual_indexes:
                missing_indexes.append(label)
                continue
            actual_item = actual_indexes[label]
            expected_key = {k: v for k, v in model.document["key"].items()}
            if actual_item.get("key") != expected_key:
                raise MigrationConflict(f"Conflicting V11 index {label}")
            if bool(model.document.get("unique")) != bool(actual_item.get("unique")):
                raise MigrationConflict(f"Conflicting V11 index uniqueness {label}")
            if model.document.get("expireAfterSeconds") != actual_item.get(
                "expireAfterSeconds"
            ):
                raise MigrationConflict(f"Conflicting V11 index TTL {label}")

    update_validators: list[str] = []
    for col, exp_validator in outbox_validators().items():
        actual_opts = existing_metadata[col].get("options", {})
        if not _same(actual_opts, _strict_options(exp_validator)):
            update_validators.append(col)

    if version == 11 and (create_collections or missing_indexes or update_validators):
        raise MigrationConflict("V11 marker without complete V11 schema")

    return PlanV11(
        version=version,
        create_collections=tuple(create_collections),
        missing_indexes=tuple(missing_indexes),
        update_validators=tuple(update_validators),
    )


async def migrate_v11(
    database: Database, *, confirm_target: str, atlas: bool = False
) -> None:
    if confirm_target != database.name:
        raise MigrationConflict("Explicit database confirmation required")
    plan = await inspect_v11(database, atlas=atlas)
    if plan.version == SCHEMA_VERSION:
        return

    await database[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY, "version": 10},
        {"$set": {"v11_migration": "in_progress"}},
    )
    plan = await inspect_v11(database, atlas=atlas)

    if V11_WEBHOOK_COLLECTION in plan.create_collections:
        if not await _metadata(database, [V11_WEBHOOK_COLLECTION]):
            await database.create_collection(
                V11_WEBHOOK_COLLECTION,
                check_exists=False,
                validator=webhook_validator(),
                validationLevel="strict",
                validationAction="error",
            )

    if plan.missing_indexes:
        await database[V11_WEBHOOK_COLLECTION].create_indexes(webhook_indexes())

    validators = outbox_validators()
    for col in plan.update_validators:
        await database.command(
            {
                "collMod": col,
                "validator": validators[col],
                "validationLevel": "strict",
                "validationAction": "error",
            }
        )

    completed = await inspect_v11(database, atlas=atlas)
    if completed != PlanV11(10, (), (), ()):
        raise MigrationConflict("V11 collections, indexes, or validators incomplete")

    result = await database[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY, "version": 10},
        {"$set": {"version": SCHEMA_VERSION}, "$unset": {"v11_migration": ""}},
    )
    if result.modified_count != 1:
        raise MigrationConflict("V11 marker update failed")

    if await inspect_v11(database, atlas=atlas) != PlanV11(SCHEMA_VERSION, (), (), ()):
        raise MigrationConflict("V11 verification failed")
