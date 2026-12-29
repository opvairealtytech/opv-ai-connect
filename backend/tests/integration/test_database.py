import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from app.core.config import Settings
from app.db.mongo import MongoDatabase
from app.main import create_app

URI = "mongodb://opv:sensitive-placeholder@localhost:27017"


def database_settings() -> Settings:
    return Settings(
        _env_file=None,
        environment="testing",
        mongodb_enabled=True,
        mongodb_uri=URI,
    )


def fake_client() -> Mock:
    client = Mock()
    client.admin = Mock()
    client.admin.command = AsyncMock(return_value={"ok": 1})
    client.close = AsyncMock()
    return client


def test_database_health_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    client_factory = Mock()
    monkeypatch.setattr("app.db.mongo.AsyncMongoClient", client_factory)
    api = create_app(
        Settings(_env_file=None, environment="testing", mongodb_enabled=False)
    )
    with TestClient(api) as client:
        response = client.get("/api/v1/health/database")
        assert response.status_code == 503
        assert response.json() == {"status": "disabled"}
        assert client.get("/api/v1/health/live").json() == {"status": "alive"}
    client_factory.assert_not_called()


def test_database_health_success_reuses_client_and_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = fake_client()
    client_factory = Mock(return_value=client)
    monkeypatch.setattr("app.db.mongo.AsyncMongoClient", client_factory)
    api = create_app(database_settings())
    with TestClient(api) as test_client:
        response = test_client.get("/api/v1/health/database")
        assert response.status_code == 200
        assert response.json() == {"status": "connected"}
        assert test_client.get("/api/v1/health").json() == {"status": "ok"}
    client_factory.assert_called_once_with(
        URI,
        maxPoolSize=10,
        minPoolSize=0,
        waitQueueTimeoutMS=5000,
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000,
        socketTimeoutMS=10000,
        tls=True,
        tz_aware=True,
    )
    assert client.admin.command.await_count == 2
    client.close.assert_awaited_once()


def test_failed_connection_keeps_liveness_and_redacts_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = fake_client()
    client.admin.command.side_effect = ServerSelectionTimeoutError(URI)
    monkeypatch.setattr("app.db.mongo.AsyncMongoClient", Mock(return_value=client))
    api = create_app(database_settings())
    logger = Mock()
    api.state.logger = logger
    with TestClient(api) as test_client:
        response = test_client.get("/api/v1/health/database")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}
        assert test_client.get("/api/v1/health/live").status_code == 200
        assert test_client.get("/api/v1/health").status_code == 200
    assert URI not in response.text
    assert URI not in str(logger.mock_calls)
    logger.warning.assert_called_once_with(
        "MongoDB unavailable; database readiness is unavailable."
    )
    client.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_ping_timeout_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    client = fake_client()
    client.admin.command.side_effect = asyncio.TimeoutError
    monkeypatch.setattr("app.db.mongo.AsyncMongoClient", Mock(return_value=client))
    database = MongoDatabase(database_settings())
    assert await database.connect() is False
    assert database.connected is False
    await database.close()
    client.close.assert_awaited_once()
