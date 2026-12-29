"""Ownership and readiness checks for disposable integration databases."""

import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from app.core.v8_target import LOCAL_URI
from app.db.repository import Database


async def _users_uuid(db: Database) -> object:
    async for metadata in await db.list_collections(filter={"name": "users"}):
        info = metadata.get("info")
        if isinstance(info, dict):
            return info.get("uuid")
    return None


@asynccontextmanager
async def disposable_database(name: str) -> AsyncIterator[Database]:
    if os.getenv("OPV_RUN_LOCAL_RS_TEST") != "true":
        pytest.skip("Set OPV_RUN_LOCAL_RS_TEST=true to enable replica-set fixtures.")
    if os.getenv("OPV_LOCAL_RS_URI", LOCAL_URI) != LOCAL_URI:
        pytest.fail("Expected the pinned direct loopback rs0 URI.")
    if not re.fullmatch(
        r"opv_(?:local_rs_test_[0-9a-f]{12}|v6_rehearsal_[0-9a-f]{12}(?:_restore)?"
        r"|v8_restore_[0-9a-f]{32})",
        name,
    ):
        pytest.fail("Invalid disposable database name")
    async with AsyncMongoClient[dict[str, object]](
        LOCAL_URI, tz_aware=True, serverSelectionTimeoutMS=5000
    ) as client:
        try:
            hello = await client.admin.command("hello")
        except PyMongoError as exc:
            pytest.fail(
                "Replica-set tests enabled but local MongoDB rs0 is unavailable "
                f"({type(exc).__name__}). Start docker-compose.local-rs.yml.",
                pytrace=False,
            )
        if hello.get("setName") != "rs0" or hello.get("isWritablePrimary") is not True:
            pytest.fail("Replica-set tests require a writable local rs0 primary.")
        if name in await client.list_database_names():
            pytest.fail("Refusing to reuse an existing database")
        db = client[name]
        # Keep the exact schema under test. collMod preserves the collection UUID.
        await db.create_collection("users")
        owner = await _users_uuid(db)
        if owner is None:
            pytest.fail("Cannot verify fixture ownership")
        try:
            yield db
        finally:
            if db.name != name or owner != await _users_uuid(db):
                pytest.fail("Refusing cleanup without fixture ownership")
            await client.drop_database(name)
