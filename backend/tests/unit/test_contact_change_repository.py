from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId

from app.db.repository import Database
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.models import ContactChangePurpose, ContactChangeStage


class FakeCollection:
    def __init__(self) -> None:
        self.insert_one = AsyncMock()
        self.find_one_and_update = AsyncMock(return_value=None)
        self.update_many = AsyncMock(return_value=SimpleNamespace(modified_count=0))


class FakeDatabase:
    def __init__(self) -> None:
        self.collection = FakeCollection()

    def __getitem__(self, name: str) -> FakeCollection:
        assert name == "auth_contact_change_challenges"
        return self.collection


@pytest.mark.asyncio
async def test_contact_change_challenge_is_user_purpose_bound() -> None:
    database = FakeDatabase()
    repository = ContactChangeRepository(cast(Database, database))
    user_id = ObjectId()

    await repository.consume(
        challenge_id="c" * 32,
        user_id=user_id,
        purpose=ContactChangePurpose.EMAIL,
        operation_id="o" * 32,
        stage=ContactChangeStage.EXISTING,
        otp_digest="d" * 64,
        maximum_attempts=5,
    )

    call = database.collection.find_one_and_update.await_args
    assert call is not None
    query = call.args[0]
    assert query["challenge_id"] == "c" * 32
    assert query["user_id"] == user_id
    assert query["purpose"] == "email"
    assert query["operation_id"] == "o" * 32
    assert query["stage"] == "existing"
    assert query["attempt_count"]["$lt"] == 5


@pytest.mark.asyncio
async def test_contact_change_supersession_invalidation_is_user_scoped() -> None:
    database = FakeDatabase()
    repository = ContactChangeRepository(cast(Database, database))
    user_id = ObjectId()

    await repository.invalidate_for_user(
        user_id,
        purpose=ContactChangePurpose.MOBILE,
    )

    call = database.collection.update_many.await_args
    assert call is not None
    query = call.args[0]
    assert query["user_id"] == user_id
    assert query["purpose"] == "mobile"
