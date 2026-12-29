from __future__ import annotations

from typing import Any

import pytest
from bson import ObjectId

from app.db.migration_v8 import MigrationConflict
from app.db.migration_v9 import SCHEMA_KEY, SCHEMA_VERSION_COLLECTION, migrate_v9
from app.db.migration_v10 import (
    INDEXES,
    V10_COLLECTIONS,
    PlanV10,
    inspect_v10,
    migrate_v10,
)
from tests.integration import test_local_replica_set as local

rs_db = local.rs_db

pytestmark = local.pytestmark


@pytest.mark.asyncio
async def test_v10_migration_preserves_v9_and_is_idempotent(rs_db: Any) -> None:
    await migrate_v9(rs_db, confirm_target=rs_db.name)
    sentinel_id = ObjectId()
    await rs_db["agent_create_requests"].insert_one(
        {
            "_id": sentinel_id,
            "organization_id": ObjectId(),
            "created_at": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ),
        }
    )
    before = await rs_db["agent_create_requests"].find_one({"_id": sentinel_id})
    await migrate_v10(rs_db, confirm_target=rs_db.name)
    assert await inspect_v10(rs_db) == PlanV10(10, (), ())
    assert await rs_db["agent_create_requests"].find_one({"_id": sentinel_id}) == before

    await migrate_v10(rs_db, confirm_target=rs_db.name)
    assert await inspect_v10(rs_db) == PlanV10(10, (), ())
    names = set(await rs_db.list_collection_names())
    assert set(V10_COLLECTIONS) <= names
    for name, models in INDEXES.items():
        indexes = {
            item["name"]: item async for item in await rs_db[name].list_indexes()
        }
        for model in models:
            label = str(model.document["name"])
            assert label in indexes
            assert indexes[label]["unique"] is True
            assert list(indexes[label]["key"].items()) == list(
                model.document["key"].items()
            )


@pytest.mark.asyncio
async def test_v10_rejects_downgrade_and_conflicting_marker(rs_db: Any) -> None:
    await migrate_v9(rs_db, confirm_target=rs_db.name)
    await migrate_v10(rs_db, confirm_target=rs_db.name)
    await rs_db[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY}, {"$set": {"version": 9}}
    )
    with pytest.raises(MigrationConflict):
        await inspect_v10(rs_db)


@pytest.mark.asyncio
async def test_v10_resume_after_interruption(rs_db: Any) -> None:
    await migrate_v9(rs_db, confirm_target=rs_db.name)
    await rs_db[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY}, {"$set": {"v10_migration": "in_progress"}}
    )
    await rs_db["knowledge_sources"].drop()
    await migrate_v10(rs_db, confirm_target=rs_db.name)
    await migrate_v10(rs_db, confirm_target=rs_db.name)
    assert await inspect_v10(rs_db) == PlanV10(10, (), ())
    await rs_db[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY}, {"$set": {"version": 11}}
    )
    with pytest.raises(MigrationConflict):
        await inspect_v10(rs_db)
