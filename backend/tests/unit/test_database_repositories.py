from typing import cast
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError, OperationFailure

from app.db.exceptions import (
    DuplicateRecordError,
    InvalidReferenceError,
    MigrationOperationError,
)
from app.db.initialization import (
    COLLECTION_VALIDATORS,
    INDEX_DEFINITIONS,
    SCHEMA_VERSION_COLLECTION,
    initialize_database,
    schema_plan,
)
from app.db.repository import Database
from app.db.tenant import OrganizationContext
from app.modules.audit.models import ResourceType
from app.modules.audit.repository import AuditLogRepository
from app.modules.audit.schemas import AuditLogCreate
from app.modules.memberships.repository import MembershipRepository
from app.modules.memberships.schemas import MembershipCreate
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserCreate


class FakeCollection:
    def __init__(self) -> None:
        self.find_one = AsyncMock(return_value=None)
        self.insert_one = AsyncMock()
        self.find_one_and_update = AsyncMock(return_value=None)
        self.update_many = AsyncMock()
        self.create_indexes = AsyncMock()
        self.update_one = AsyncMock()


class FakeDatabase:
    def __init__(self) -> None:
        self.collections: dict[str, FakeCollection] = {}
        self.list_collection_names = AsyncMock(return_value=[])
        self.command = AsyncMock()
        self.create_collection = AsyncMock()

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())


def awaited_args(mock: AsyncMock) -> tuple[object, ...]:
    call = mock.await_args
    assert call is not None
    return call.args


@pytest.mark.asyncio
async def test_membership_create_scopes_role_to_context_organization() -> None:
    database = FakeDatabase()
    database["organizations"].find_one.return_value = {"_id": ObjectId()}
    database["users"].find_one.return_value = {"_id": ObjectId()}
    database["roles"].find_one.return_value = {"_id": ObjectId()}
    context = OrganizationContext(organization_id=ObjectId(), actor_user_id=ObjectId())
    data = MembershipCreate(user_id=ObjectId(), role_id=ObjectId())

    await MembershipRepository(cast(Database, database)).create(context, data)

    assert awaited_args(database["roles"].find_one)[0] == {
        "_id": data.role_id,
        "organization_id": context.organization_id,
    }
    inserted = awaited_args(database["memberships"].insert_one)[0]
    assert isinstance(inserted, dict)
    assert inserted["organization_id"] == context.organization_id
    assert inserted["user_id"] == data.user_id


@pytest.mark.asyncio
async def test_membership_create_rejects_role_from_another_organization() -> None:
    database = FakeDatabase()
    database["organizations"].find_one.return_value = {"_id": ObjectId()}
    database["users"].find_one.return_value = {"_id": ObjectId()}
    database["roles"].find_one.return_value = None
    context = OrganizationContext(organization_id=ObjectId(), actor_user_id=ObjectId())
    data = MembershipCreate(user_id=ObjectId(), role_id=ObjectId())

    with pytest.raises(InvalidReferenceError):
        await MembershipRepository(cast(Database, database)).create(context, data)

    database["memberships"].insert_one.assert_not_awaited()
    role_query = awaited_args(database["roles"].find_one)[0]
    assert isinstance(role_query, dict)
    assert role_query["organization_id"] == (context.organization_id)


@pytest.mark.asyncio
async def test_membership_read_is_scoped_to_context_organization() -> None:
    database = FakeDatabase()
    context = OrganizationContext(organization_id=ObjectId(), actor_user_id=ObjectId())
    membership_id = ObjectId()

    await MembershipRepository(cast(Database, database)).get(context, membership_id)

    assert awaited_args(database["memberships"].find_one)[0] == {
        "_id": membership_id,
        "organization_id": context.organization_id,
    }


@pytest.mark.asyncio
async def test_user_duplicate_key_is_mapped_without_database_details() -> None:
    database = FakeDatabase()
    database["users"].insert_one.side_effect = DuplicateKeyError(
        "duplicate sensitive-index-detail"
    )
    data = UserCreate(email="person@example.org", full_name="Test User")

    with pytest.raises(DuplicateRecordError) as exc_info:
        await UserRepository(cast(Database, database)).create(data)

    assert str(exc_info.value) == "User already exists"
    assert "sensitive-index-detail" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_user_soft_delete_never_deletes_the_persisted_record() -> None:
    database = FakeDatabase()
    user_id = ObjectId()

    await UserRepository(cast(Database, database)).soft_delete(user_id)

    query, update = awaited_args(database["users"].find_one_and_update)[:2]
    assert isinstance(query, dict)
    assert isinstance(update, dict)
    assert query == {"_id": user_id, "deleted_at": None}
    assert set(update["$set"]) == {"deleted_at", "updated_at"}


@pytest.mark.asyncio
async def test_user_complete_onboarding_requires_verified_contacts() -> None:
    database = FakeDatabase()
    user_id = ObjectId()

    await UserRepository(cast(Database, database)).complete_onboarding(user_id)

    query, update = awaited_args(database["users"].find_one_and_update)[:2]
    assert isinstance(query, dict)
    assert isinstance(update, dict)
    assert query["_id"] == user_id
    assert query["email_verified_at"] == {"$ne": None}
    assert query["phone_verified_at"] == {"$ne": None}
    assert query["onboarding_status"] == "pending_onboarding"
    assert update["$set"]["onboarding_status"] == "completed"


@pytest.mark.asyncio
async def test_audit_append_derives_tenant_and_actor_from_context() -> None:
    database = FakeDatabase()
    organization_id = ObjectId()
    actor_user_id = ObjectId()
    resource_id = ObjectId()
    database["organizations"].find_one.return_value = {"_id": organization_id}
    database["users"].find_one.return_value = {"_id": actor_user_id}
    database["roles"].find_one.return_value = {
        "_id": resource_id,
        "organization_id": organization_id,
    }
    context = OrganizationContext(
        organization_id=organization_id, actor_user_id=actor_user_id
    )
    data = AuditLogCreate(
        action="role.created",
        resource_type=ResourceType.ROLE,
        resource_id=resource_id,
        request_id="request-123",
    )

    await AuditLogRepository(cast(Database, database)).append(context, data)

    inserted = awaited_args(database["audit_logs"].insert_one)[0]
    assert isinstance(inserted, dict)
    assert inserted["organization_id"] == organization_id
    assert inserted["actor_user_id"] == actor_user_id


def test_audit_repository_exposes_no_mutation_or_delete_operations() -> None:
    assert not hasattr(AuditLogRepository, "update")
    assert not hasattr(AuditLogRepository, "delete")


def test_users_validator_supports_pending_status() -> None:
    validator = COLLECTION_VALIDATORS["users"]["$jsonSchema"]
    assert isinstance(validator, dict)
    properties = validator["properties"]
    assert isinstance(properties, dict)
    status = properties["status"]
    assert isinstance(status, dict)
    assert "pending" in status["enum"]


def test_v6_session_device_fields_are_optional_for_v5_records() -> None:
    validator = COLLECTION_VALIDATORS["auth_sessions"]["$jsonSchema"]
    assert isinstance(validator, dict)
    required = validator["required"]
    assert "device_type" not in required
    properties = validator["properties"]
    assert isinstance(properties, dict)
    assert "device_type" in properties


def test_schema_plan_and_indexes_are_versioned_and_named() -> None:
    plan = schema_plan()
    assert any("schema version 6" in operation for operation in plan)
    assert any("users_normalized_email_uq" in operation for operation in plan)
    assert any("memberships_org_user_uq" in operation for operation in plan)
    assert {index.collection for index in INDEX_DEFINITIONS} == {
        "users",
        "organizations",
        "memberships",
        "roles",
        "audit_logs",
        "email_verification_tokens",
        "auth_audit_events",
        "auth_rate_limits",
        "auth_otp_challenges",
        "auth_otp_active_challenges",
        "auth_otp_delivery_outbox",
        "auth_sessions",
        "auth_contact_change_challenges",
        "notification_outbox",
        "provider_webhook_events",
    }
    assert len(INDEX_DEFINITIONS) == 42
    assert len({index.name for index in INDEX_DEFINITIONS}) == len(INDEX_DEFINITIONS)
    assert all(
        index.unique for index in INDEX_DEFINITIONS if index.name.endswith("_uq")
    )


@pytest.mark.asyncio
async def test_schema_initialization_rejects_future_version() -> None:
    database = FakeDatabase()
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 999}

    with pytest.raises(ValueError, match="newer"):
        await initialize_database(cast(Database, database), apply=True)

    database.command.assert_not_awaited()
    database.create_collection.assert_not_awaited()


@pytest.mark.asyncio
async def test_schema_v1_upgrade_sets_legacy_fields_without_terms_acceptance() -> None:
    database = FakeDatabase()
    database.list_collection_names.return_value = list(COLLECTION_VALIDATORS)
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 1}

    await initialize_database(cast(Database, database), apply=True)

    onboarding_update = database["users"].update_many.await_args_list[0]
    consent_update = database["users"].update_many.await_args_list[1]
    assert onboarding_update.args == (
        {"onboarding_status": {"$exists": False}},
        {"$set": {"onboarding_status": "legacy"}},
    )
    assert consent_update.args == (
        {"marketing_consent": {"$exists": False}},
        {"$set": {"marketing_consent": False}},
    )
    assert version_collection.update_one.await_count == 1


@pytest.mark.asyncio
async def test_partial_schema_failure_does_not_record_version_five() -> None:
    database = FakeDatabase()
    database.list_collection_names.return_value = list(COLLECTION_VALIDATORS)
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 1}
    database["email_verification_tokens"].create_indexes.side_effect = RuntimeError(
        "simulated partial index failure"
    )

    with pytest.raises(RuntimeError, match="partial index failure"):
        await initialize_database(cast(Database, database), apply=True)

    version_collection.update_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_collmod_operation_failure_reports_safe_diagnostic_fields() -> None:
    database = FakeDatabase()
    database.list_collection_names.return_value = list(COLLECTION_VALIDATORS)
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 1}
    database.command.side_effect = OperationFailure(
        "mongodb://user:password@host/db validator rejected customer@example.org",
        code=40324,
        details={"codeName": "Location40324"},
    )

    with pytest.raises(MigrationOperationError) as exc_info:
        await initialize_database(cast(Database, database), apply=True)

    diagnostic = exc_info.value
    assert diagnostic.operation == "collMod validator"
    assert diagnostic.collection == "users"
    assert diagnostic.index_name is None
    assert diagnostic.error_code == 40324
    assert diagnostic.error_code_name == "Location40324"
    assert "password" not in diagnostic.sanitized_message.lower()
    assert "mongodb://user:" not in diagnostic.sanitized_message
    assert "customer@example.org" not in diagnostic.sanitized_message
    version_collection.update_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_index_operation_failure_reports_collection_and_index() -> None:
    database = FakeDatabase()
    database.list_collection_names.return_value = list(COLLECTION_VALIDATORS)
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 1}
    database["email_verification_tokens"].create_indexes.side_effect = OperationFailure(
        "Index with name already exists with different options",
        code=85,
        details={"codeName": "IndexOptionsConflict"},
    )

    with pytest.raises(MigrationOperationError) as exc_info:
        await initialize_database(cast(Database, database), apply=True)

    diagnostic = exc_info.value
    assert diagnostic.operation == "create index"
    assert diagnostic.collection == "email_verification_tokens"
    assert diagnostic.index_name == "email_verification_tokens_digest_uq"
    assert diagnostic.error_code == 85
    assert diagnostic.error_code_name == "IndexOptionsConflict"
    version_collection.update_one.assert_not_awaited()


def test_migration_diagnostic_redacts_credential_patterns() -> None:
    diagnostic = MigrationOperationError(
        operation="create index",
        collection="auth_audit_events",
        index_name="auth_audit_events_created",
        error_code=13,
        error_code_name="Unauthorized",
        message=(
            "unauthorized password=secret123 "
            "mongodb+srv://user:password@cluster.example/test "
            "authorization=Bearer sensitive"
        ),
    )

    assert "secret123" not in diagnostic.sanitized_message
    assert "password@" not in diagnostic.sanitized_message
    assert "Bearer sensitive" not in diagnostic.sanitized_message
    assert "sensitive" not in diagnostic.sanitized_message


@pytest.mark.asyncio
async def test_schema_initialization_is_explicit_and_repeatable() -> None:
    database = FakeDatabase()
    database.list_collection_names.return_value = list(COLLECTION_VALIDATORS)
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 1}

    plan = await initialize_database(cast(Database, database))
    assert plan == schema_plan()
    database.list_collection_names.assert_not_awaited()
    database.command.assert_not_awaited()

    await initialize_database(cast(Database, database), apply=True)
    await initialize_database(cast(Database, database), apply=True)

    assert database.command.await_count == 2 * len(COLLECTION_VALIDATORS)
    database.create_collection.assert_not_awaited()
    for collection_name in {item.collection for item in INDEX_DEFINITIONS}:
        expected_index_calls = 2 * sum(
            item.collection == collection_name for item in INDEX_DEFINITIONS
        )
        assert (
            database[collection_name].create_indexes.await_count == expected_index_calls
        )
    assert version_collection.update_one.await_count == 2


@pytest.mark.asyncio
async def test_schema_v2_upgrades_without_recreating_existing_collections() -> None:
    database = FakeDatabase()
    existing_collections = list(COLLECTION_VALIDATORS)
    database.list_collection_names.return_value = existing_collections
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 2}

    await initialize_database(cast(Database, database), apply=True)

    database.create_collection.assert_not_awaited()
    assert database.command.await_count == len(COLLECTION_VALIDATORS)
    assert version_collection.update_one.await_args is not None
    assert version_collection.update_one.await_args.args[1]["$max"]["version"] == 6
    assert database["users"].update_many.await_count == 2
    assert set(database.collections).issuperset(existing_collections)
    assert not hasattr(database, "drop_collection")


@pytest.mark.asyncio
async def test_synthetic_nonempty_v2_migration_preserves_user_records() -> None:
    database = FakeDatabase()
    database.list_collection_names.return_value = list(COLLECTION_VALIDATORS)
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 2}

    users: list[dict[str, object]] = [
        {
            "_id": "keep-1",
            "email": "one@example.org",
            "normalized_email": "one@example.org",
            "status": "active",
        },
        {
            "_id": "keep-2",
            "email": "two@example.org",
            "normalized_email": "two@example.org",
            "status": "suspended",
            "onboarding_status": "completed",
            "marketing_consent": True,
        },
    ]

    async def apply_legacy_backfill(
        query: dict[str, object],
        update: dict[str, object],
    ) -> None:
        for user in users:
            field = next(iter(query))
            if field not in user:
                changes = cast(dict[str, object], update["$set"])
                user[field] = changes[field]

    database["users"].update_many.side_effect = apply_legacy_backfill

    await initialize_database(cast(Database, database), apply=True)

    assert users[0]["email"] == "one@example.org"
    assert users[0]["status"] == "active"
    assert users[0]["onboarding_status"] == "legacy"
    assert users[0]["marketing_consent"] is False
    assert users[1]["onboarding_status"] == "completed"
    assert users[1]["marketing_consent"] is True
    assert users[1]["status"] == "suspended"
    assert database["users"].update_many.await_count == 2


@pytest.mark.asyncio
async def test_v2_migration_uses_strict_validators_and_records_v6_last() -> None:
    database = FakeDatabase()
    database.list_collection_names.return_value = list(COLLECTION_VALIDATORS)
    version_collection = database[SCHEMA_VERSION_COLLECTION]
    version_collection.find_one.return_value = {"version": 2}

    await initialize_database(cast(Database, database), apply=True)

    for call in database.command.await_args_list:
        command = call.args[0]
        assert command["validationLevel"] == "strict"
        assert command["validationAction"] == "error"
        assert "$jsonSchema" in command["validator"]
    assert version_collection.update_one.await_count == 1
