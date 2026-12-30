"""V9 DDL runs only against disposable, explicitly confirmed V8 fixtures."""

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from bson import BSON, ObjectId
from pymongo import AsyncMongoClient, monitoring
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.errors import OperationFailure

from app.core.v8_target import LOCAL_URI
from app.db import migration_v9 as migration
from app.db.base import utc_now
from app.db.initialization import initialize_database
from app.db.migration_v7 import migrate_v7
from app.db.migration_v8 import MigrationConflict, Plan, migrate_v8
from app.db.migration_v9 import SCHEMA_KEY, V9_COLLECTIONS, inspect_v9, migrate_v9
from app.modules.notifications.models import NotificationChannel
from app.modules.notifications.repository import NotificationRepository
from scripts.rehearse_migration_v9 import main
from tests.integration import test_h2_agents_http as h2
from tests.integration import test_local_replica_set as local

pytestmark = h2.pytestmark
require_direct_loopback = h2.require_direct_loopback
rs_db = local.rs_db
api = h2.api
MARKER = {"_id": SCHEMA_KEY}


class Commands(monitoring.CommandListener):
    def __init__(self) -> None:
        self.names: list[str] = []
        self.filtered = False

    def started(self, event: monitoring.CommandStartedEvent) -> None:
        self.names.append(event.command_name)
        if event.command_name == "listCollections" and "filter" in event.command:
            self.filtered = True

    def succeeded(self, event: monitoring.CommandSucceededEvent) -> None:
        pass

    def failed(self, event: monitoring.CommandFailedEvent) -> None:
        pass


async def snapshot(db: Any) -> dict[str, Any]:
    result = {}
    async for row in await db.list_collections():
        name = row["name"]
        indexes = [BSON.encode(dict(i)) async for i in await db[name].list_indexes()]
        docs = [d async for d in db[name].find().sort("_id", 1)]
        result[name] = (BSON.encode(row), sorted(indexes), docs)
    return result


async def test_preserves_v8(api: Any) -> None:
    client, root, db, org = api
    role = await db.roles.find_one({"organization_id": org, "name": "Viewer"})
    invite = await client.post(
        root.removesuffix("/agents") + "/invitations",
        json={"email": "synthetic@example.org", "role_id": str(role["_id"])},
    )
    assert invite.status_code == 200
    user = await db.users.find_one({})
    await NotificationRepository(db).enqueue(
        contact_change_id="n" * 32,
        user_id=user["_id"],
        channel=NotificationChannel.EMAIL,
        encrypted_recipient="fixture",
        encrypted_message="fixture",
        expires_at=utc_now() + timedelta(hours=1),
    )
    before = await snapshot(db)
    assert len(before) == 19
    assert sum(len(row[1]) for row in before.values()) == 69
    print("V8 synthetic record count", sum(len(row[2]) for row in before.values()))
    for name in (
        "users",
        "auth_sessions",
        "organizations",
        "memberships",
        "roles",
        "organization_invitations",
        "organization_invitation_outbox",
        "notification_outbox",
        "audit_logs",
        "opv_schema_versions",
    ):
        assert before[name][2]
    listener = Commands()
    monitored: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
        LOCAL_URI, tz_aware=True, event_listeners=[listener]
    )
    target = monitored[db.name]
    try:
        plan = await inspect_v9(target)
        assert plan.version == 8 and len(plan.create) == 4 and len(plan.missing) == 5
        assert set(listener.names) <= {
            "hello",
            "find",
            "listCollections",
            "listIndexes",
            "getMore",
            "killCursors",
        }
        assert before == await snapshot(db)
        with pytest.raises(MigrationConflict):
            await migrate_v9(target, confirm_target="wrong")
        await migrate_v9(target, confirm_target=db.name)
        assert listener.names.count("create") == 4
        assert listener.names.count("update") == 1
        assert "collMod" not in listener.names
        after = await snapshot(db)
        assert set(after) == set(before) | set(V9_COLLECTIONS)
        before["opv_schema_versions"][2][0]["version"] = 9
        for name, (metadata, indexes, documents) in before.items():
            assert after[name][:2] == (metadata, indexes)
            assert [BSON.encode(d) for d in after[name][2]] == [
                BSON.encode(d) for d in documents
            ]
        assert sum(len(after[n][1]) - 1 for n in V9_COLLECTIONS) == 5
        listener.names.clear()
        await migrate_v9(target, confirm_target=db.name)
        assert await inspect_v9(target) == Plan(9, (), ())
        assert set(listener.names) <= {
            "hello",
            "find",
            "listCollections",
            "listIndexes",
            "getMore",
            "killCursors",
        }
        assert "listCollections" in listener.names and not listener.filtered
        assert await snapshot(db) == after
        with pytest.raises(ValueError):
            await initialize_database(db, apply=True)
        await migrate_v7(db)
        with pytest.raises(MigrationConflict):
            await migrate_v8(db)
        assert await snapshot(db) == after
    finally:
        await monitored.close()


async def test_bad_markers(rs_db: Any) -> None:
    db = rs_db
    for version in (6, 7, 10, None, "8", True, 8.0):
        await db.opv_schema_versions.update_one(MARKER, {"$set": {"version": version}})
        with pytest.raises(MigrationConflict):
            await migrate_v9(db, confirm_target=db.name)
        assert not set(V9_COLLECTIONS).intersection(await db.list_collection_names())
    await db.opv_schema_versions.delete_one(MARKER)
    with pytest.raises(MigrationConflict):
        await inspect_v9(db)


async def provision(db: Any, name: str) -> None:
    await db.create_collection(
        name,
        check_exists=False,
        validator={"$jsonSchema": migration.agent_validators()[name]},
        validationLevel="strict",
        validationAction="error",
    )


@pytest.mark.parametrize(
    "kind", ["validator", "data", "order", "unique", "filter", "extra"]
)
async def test_conflicts_before_ddl(rs_db: Any, kind: str) -> None:
    db = rs_db
    name = "agent_publish_requests"
    if kind == "validator":
        await db.create_collection(
            name, check_exists=False, validator={"$jsonSchema": {"bsonType": "object"}}
        )
    else:
        await provision(db, name)
        if kind == "data":
            await db[name].insert_one(
                {"organization_id": ObjectId(), "created_at": utc_now()}
            )
        else:
            spec = migration.INDEXES[name][0].document
            keys = list(spec["key"].items())
            options: dict[str, Any] = {}
            if kind == "filter":
                options["partialFilterExpression"] = {"operation": "agent.publish"}
            await db[name].create_index(
                keys[::-1] if kind == "order" else keys,
                name="unexpected" if kind == "extra" else spec["name"],
                unique=kind != "unique",
                **options,
            )
    before = await snapshot(db)
    with pytest.raises(MigrationConflict):
        await migrate_v9(db, confirm_target=db.name)
    assert await snapshot(db) == before


async def test_interrupt_and_resume(
    rs_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = rs_db
    await provision(db, "agent_versions")
    await db.agent_versions.create_indexes(migration.INDEXES["agent_versions"][:1])
    plan = await inspect_v9(db)
    assert len(plan.create) == 3 and len(plan.missing) == 4
    with monkeypatch.context() as patch:
        patch.setattr(
            AsyncCollection,
            "create_indexes",
            AsyncMock(side_effect=OperationFailure("interrupted")),
        )
        with pytest.raises(OperationFailure):
            await migrate_v9(db, confirm_target=db.name)
    plan = await inspect_v9(db)
    assert plan.version == 8 and not plan.create and len(plan.missing) == 4
    await migrate_v9(db, confirm_target=db.name)
    assert await inspect_v9(db) == Plan(9, (), ())


async def test_marker_requires_complete_schema(
    rs_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = rs_db
    with monkeypatch.context() as patch:
        patch.setattr(AsyncCollection, "create_indexes", AsyncMock(return_value=[]))
        with pytest.raises(MigrationConflict, match="Incomplete"):
            await migrate_v9(db, confirm_target=db.name)
    assert (await inspect_v9(db)).version == 8
    await migrate_v9(db, confirm_target=db.name)
    await db.agent_definitions.create_index("unexpected")
    with pytest.raises(MigrationConflict):
        await migrate_v9(db, confirm_target=db.name)
    assert (await db.opv_schema_versions.find_one(MARKER))["version"] == 9


async def test_invalid_v8_definitions(rs_db: Any) -> None:
    db = rs_db
    await db.command("collMod", "organization_invitations", validationLevel="moderate")
    with pytest.raises(MigrationConflict):
        await migrate_v9(db, confirm_target=db.name)
    assert not set(V9_COLLECTIONS).intersection(await db.list_collection_names())


async def test_runner_round_trip(rs_db: Any) -> None:
    name = rs_db.name
    before = await snapshot(rs_db)
    await asyncio.to_thread(main, ["--inspect", "--database", name])
    assert await snapshot(rs_db) == before
    apply = ["--apply", "--database", name, "--confirm-target", name]
    await asyncio.to_thread(main, apply)
    after = await snapshot(rs_db)
    assert len(after) == 23 and after["opv_schema_versions"][2][0]["version"] == 9
    await asyncio.to_thread(main, apply)
    assert await snapshot(rs_db) == after


async def test_lost_marker_race(rs_db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    db = rs_db
    original = AsyncCollection.update_one

    async def race(collection: Any, *args: Any, **kwargs: Any) -> Any:
        assert collection.name == "opv_schema_versions"
        await original(collection, MARKER, {"$set": {"version": 10}})
        return await original(collection, *args, **kwargs)

    monkeypatch.setattr(AsyncCollection, "update_one", race)
    with pytest.raises(MigrationConflict):
        await migrate_v9(db, confirm_target=db.name)
    assert (await db.opv_schema_versions.find_one(MARKER))["version"] == 10
