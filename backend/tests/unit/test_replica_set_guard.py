"""Negative paths must never need a MongoDB server."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from pymongo.errors import ServerSelectionTimeoutError

from app.core.v8_target import LOCAL_URI
from tests.integration import replica_set

NAME = "opv_local_rs_test_0123456789ab"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setenv("OPV_RUN_LOCAL_RS_TEST", "true")
    monkeypatch.setenv("OPV_LOCAL_RS_URI", LOCAL_URI)
    factory = MagicMock()
    monkeypatch.setattr(replica_set, "AsyncMongoClient", factory)
    mongo = MagicMock()
    factory.__getitem__.return_value.return_value.__aenter__.return_value = mongo
    mongo.admin.command = AsyncMock(
        return_value={
            "setName": "rs0",
            "isWritablePrimary": True,
        }
    )
    mongo.list_database_names = AsyncMock(return_value=[])
    mongo.drop_database = AsyncMock()
    return mongo


@pytest.mark.asyncio
async def test_unavailable_is_infrastructure_failure(client: MagicMock) -> None:
    client.admin.command.side_effect = ServerSelectionTimeoutError("offline")
    with pytest.raises(pytest.fail.Exception, match="rs0 is unavailable"):
        async with replica_set.disposable_database(NAME):
            pytest.fail("Unexpected database access")
    client.list_database_names.assert_not_awaited()
    client.drop_database.assert_not_awaited()


@pytest.mark.asyncio
async def test_existing_database_is_untouched(client: MagicMock) -> None:
    client.list_database_names.return_value = [NAME]
    with pytest.raises(pytest.fail.Exception, match="existing database"):
        async with replica_set.disposable_database(NAME):
            pytest.fail("Unexpected database access")
    client.__getitem__.assert_not_called()
    client.drop_database.assert_not_awaited()


@pytest.mark.asyncio
async def test_replaced_collection_prevents_cleanup(
    client: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = client.__getitem__.return_value
    db.name = NAME
    db.create_collection = AsyncMock()
    monkeypatch.setattr(
        replica_set, "_users_uuid", AsyncMock(side_effect=[b"ours", b"other"])
    )
    with pytest.raises(pytest.fail.Exception, match="without fixture ownership"):
        async with replica_set.disposable_database(NAME):
            db.create_collection.assert_awaited_once_with("users")
    client.drop_database.assert_not_awaited()
