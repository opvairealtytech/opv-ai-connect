"""Only disposable V7 fixtures on the runner's fixed, direct loopback endpoint."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from pymongo import AsyncMongoClient
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.monitoring import CommandListener

from app.core.v8_target import LOCAL_URI
from app.db import migration_v8
from app.db.initialization import initialize_database
from app.db.migration_v7 import migrate_v7
from app.db.migration_v8 import (
    INDEXES,
    INVITATIONS,
    OUTBOX,
    SCHEMA_KEY,
    VALIDATORS,
    MigrationConflict,
    Plan,
    inspect_v8,
    migrate_v8,
)
from scripts import migrate_v8 as runner
from tests.integration import test_local_replica_set as local
from tests.integration.replica_set import disposable_database

pytestmark = local.pytestmark


@pytest_asyncio.fixture
async def restored() -> AsyncIterator[Any]:
    async with disposable_database("opv_v8_restore_" + uuid4().hex) as db:
        await initialize_database(db, apply=True)
        await migrate_v7(db)
        yield db


async def create_partial(db: Any, name: str) -> None:
    await db.create_collection(
        name,
        validator=VALIDATORS[name],
        validationLevel="strict",
        validationAction="error",
    )


class CollectionCommands(CommandListener):
    def __init__(self) -> None:
        self.filtered: list[bool] = []

    def started(self, event: Any) -> None:
        if event.command_name == "listCollections":
            self.filtered.append("filter" in event.command)

    def succeeded(self, event: Any) -> None:
        pass

    def failed(self, event: Any) -> None:
        pass


@pytest.mark.asyncio
async def test_v8_avoids_filtered_metadata_commands(restored: Any) -> None:
    await restored.create_collection(INVITATIONS + "_old")
    trace = CollectionCommands()
    client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
        LOCAL_URI, event_listeners=[trace], serverSelectionTimeoutMS=5000
    )
    async with client:
        db = client[restored.name]
        assert (await inspect_v8(db)).create == (INVITATIONS, OUTBOX)
        await migrate_v8(db)
        await migrate_v8(db)
        assert await inspect_v8(db) == Plan(8, (), ())
    assert trace.filtered and not any(trace.filtered)


@pytest.mark.asyncio
async def test_local_cli_and_downgrade_protection(
    restored: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = restored
    monkeypatch.setattr(
        runner, "MigrationSettings", lambda: pytest.fail("Read Atlas settings")
    )
    args = ["--restore", db.name]
    before = await db.opv_schema_versions.find_one({"_id": SCHEMA_KEY})
    await asyncio.to_thread(runner.main, [*args, "--inspect"])
    assert INVITATIONS not in await db.list_collection_names()
    assert len((await inspect_v8(db)).missing) == 7
    for _ in range(2):
        await asyncio.to_thread(
            runner.main, [*args, "--apply", "--confirm-target", db.name]
        )
        assert await inspect_v8(db) == Plan(8, (), ())
    with pytest.raises(ValueError, match="newer"):
        await initialize_database(db, apply=True)
    await migrate_v7(db)
    assert await db.opv_schema_versions.find_one({"_id": SCHEMA_KEY}) == {
        **before,
        "version": 8,
    }
    for name, count in ((INVITATIONS, 5), (OUTBOX, 4)):
        assert len(await db[name].index_information()) == count


@pytest.mark.asyncio
async def test_invalid_sources_never_create_collections(restored: Any) -> None:
    db = restored
    for version in (6, 9, "7", True, None, 8):
        await db.opv_schema_versions.update_one(
            {"_id": SCHEMA_KEY}, {"$set": {"version": version}}
        )
        with pytest.raises(MigrationConflict):
            await migrate_v8(db)
        assert OUTBOX not in await db.list_collection_names()
    await db.opv_schema_versions.delete_one({"_id": SCHEMA_KEY})
    with pytest.raises(MigrationConflict):
        await migrate_v8(db)


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", ["validator", "order", "unique", "extra", "data"])
async def test_conflict_before_any_ddl(restored: Any, conflict: str) -> None:
    db = restored
    if conflict == "validator":
        await db.create_collection(OUTBOX)
    else:
        await create_partial(db, OUTBOX)
        if conflict == "data":
            await db[OUTBOX].insert_one(
                {"test": "preserve"}, bypass_document_validation=True
            )
        elif conflict == "extra":
            await db[OUTBOX].create_index("unexpected")
        else:
            keys = [("invitation_id", 1), ("generation", 1)]
            if conflict == "order":
                keys.reverse()
            await db[OUTBOX].create_index(
                keys, name="invitation_generation_uq", unique=conflict == "order"
            )
    with pytest.raises(MigrationConflict):
        await migrate_v8(db)
    assert INVITATIONS not in await db.list_collection_names()
    assert await db.opv_schema_versions.find_one({"version": 7})
    if conflict == "data":
        assert await db[OUTBOX].find_one({"test": "preserve"})


@pytest.mark.asyncio
async def test_resume_interrupted_ddl(
    restored: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = restored
    await create_partial(db, INVITATIONS)
    await db[INVITATIONS].create_indexes(INDEXES[INVITATIONS][:1])
    original = AsyncCollection.create_indexes

    async def interrupt(self: Any, *args: Any, **kwargs: Any) -> Any:
        if self.name == OUTBOX:
            raise RuntimeError("interrupted")
        return await original(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(AsyncCollection, "create_indexes", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            await migrate_v8(db)
    plan = await inspect_v8(db)
    assert plan.version == 7 and not plan.create and len(plan.missing) == 3
    await migrate_v8(db)
    assert await inspect_v8(db) == Plan(8, (), ())
    await db[INVITATIONS].drop_index("organization_invitations_expires_ttl")
    with pytest.raises(MigrationConflict, match="Missing required index"):
        await migrate_v8(db)
    assert len(await db[INVITATIONS].index_information()) == 4


@pytest.mark.asyncio
async def test_verify_before_advancing_marker(
    restored: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def skip_indexes(*args: Any, **kwargs: Any) -> list[str]:
        return []

    monkeypatch.setattr(AsyncCollection, "create_indexes", skip_indexes)
    with pytest.raises(MigrationConflict, match="Incomplete"):
        await migrate_v8(restored)
    assert await restored.opv_schema_versions.find_one({"version": 7})


@pytest.mark.asyncio
async def test_collection_appearing_after_preflight_stops_v8(
    restored: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def concurrent_create(db: Any) -> Plan:
        plan = await inspect_v8(db)
        await create_partial(db, INVITATIONS)
        return plan

    monkeypatch.setattr(migration_v8, "inspect_v8", concurrent_create)
    with pytest.raises(MigrationConflict, match="appeared after preflight"):
        await migrate_v8(restored)
    assert OUTBOX not in await restored.list_collection_names()
    assert len(await restored[INVITATIONS].index_information()) == 1
    assert await restored.opv_schema_versions.find_one({"version": 7})
