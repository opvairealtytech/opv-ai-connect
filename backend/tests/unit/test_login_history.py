from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import cast

import pytest
from bson import ObjectId

from app.db.repository import Database
from app.modules.auth.audit_repository import AuthAuditRepository


class HistoryCursor:
    def __init__(self, documents: list[dict[str, object]]) -> None:
        self.documents = documents

    def __aiter__(self) -> AsyncIterator[dict[str, object]]:
        async def iterate() -> AsyncIterator[dict[str, object]]:
            for document in self.documents:
                yield document

        return iterate()


class HistoryCollection:
    def __init__(self, documents: list[dict[str, object]]) -> None:
        self.documents = documents
        self.query: dict[str, object] | None = None

    def find(self, query: dict[str, object], **kwargs: object) -> HistoryCursor:
        self.query = query
        actor = query.get("actor_user_id")
        return HistoryCursor(
            [
                document
                for document in self.documents
                if document.get("actor_user_id") == actor
            ]
        )


class HistoryDatabase:
    def __init__(self, documents: list[dict[str, object]]) -> None:
        self.collection = HistoryCollection(documents)

    def __getitem__(self, name: str) -> HistoryCollection:
        assert name == "auth_audit_events"
        return self.collection


@pytest.mark.asyncio
async def test_login_history_is_scoped_to_actor_and_page_parameters() -> None:
    user_id = ObjectId()
    now = datetime.now(UTC)
    documents = [
        {
            "_id": ObjectId(),
            "event_type": "login_succeeded",
            "outcome": "success",
            "actor_user_id": user_id,
            "normalized_email_hash": "a" * 64,
            "ip_hash": "b" * 64,
            "request_id": "request-1",
            "reason_code": None,
            "channel": "email",
            "device_type": "desktop",
            "browser_name": "Chrome",
            "browser_version": "120",
            "os_name": "Windows",
            "os_version": "11",
            "created_at": now,
        }
    ]
    database = HistoryDatabase(documents)
    repository = AuthAuditRepository(cast(Database, database))

    events = await repository.list_history(
        user_id,
        since=now,
        limit=20,
        offset=0,
    )

    assert len(events) == 1
    query = database.collection.query
    assert query is not None
    assert query["actor_user_id"] == user_id
    assert "ip_hash" not in query


@pytest.mark.asyncio
async def test_login_history_does_not_return_cross_user_records() -> None:
    owner = ObjectId()
    other = ObjectId()
    now = datetime.now(UTC)
    documents = [
        {
            "_id": ObjectId(),
            "event_type": "login_succeeded",
            "outcome": "success",
            "actor_user_id": other,
            "normalized_email_hash": "a" * 64,
            "ip_hash": "b" * 64,
            "request_id": "request-other",
            "reason_code": None,
            "created_at": now,
        }
    ]
    database = HistoryDatabase(documents)
    repository = AuthAuditRepository(cast(Database, database))

    events = await repository.list_history(
        owner,
        since=now,
        limit=20,
        offset=0,
    )

    assert events == []
