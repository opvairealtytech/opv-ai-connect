from datetime import UTC, datetime, timedelta
from typing import cast
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

from app.db.repository import Database
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.audit_repository import AuthAuditRepository
from app.modules.auth.models import VerificationPurpose
from app.modules.auth.privacy import hmac_sha256, verification_token_digest
from app.modules.auth.rate_limit_repository import AuthRateLimitRepository
from app.modules.auth.repository import EmailVerificationTokenRepository
from app.modules.auth.schemas import RegistrationCreate, RegistrationEmailOtpRequest
from app.modules.users.models import OnboardingStatus, UserStatus
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserUpdate


class FakeCollection:
    def __init__(self) -> None:
        self.insert_one = AsyncMock()
        self.find_one = AsyncMock(return_value=None)
        self.find_one_and_update = AsyncMock(return_value=None)
        self.update_many = AsyncMock()
        self.update_many.return_value = type("Result", (), {"modified_count": 2})()


class FakeDatabase:
    def __init__(self) -> None:
        self.collections: dict[str, FakeCollection] = {}

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())


def awaited_args(mock: AsyncMock) -> tuple[object, ...]:
    call = mock.await_args
    assert call is not None
    return call.args


def test_registration_schema_defaults_marketing_consent() -> None:
    data = RegistrationCreate(
        email="customer@example.org",
        first_name="Casey",
        last_name="Customer",
        country_code="GB",
        company_website="https://example.org",
        terms_accepted=True,
    )
    assert data.marketing_consent is False


@pytest.mark.parametrize("country", ["", "USA", "12", "U"])
def test_registration_schema_rejects_invalid_country(country: str) -> None:
    with pytest.raises(ValidationError):
        RegistrationCreate(
            email="customer@example.org",
            first_name="Casey",
            last_name="Customer",
            country_code=country,
            company_website="https://example.org",
            terms_accepted=True,
        )


@pytest.mark.parametrize(
    ("email", "website"),
    [
        ("not-an-email", "https://example.org"),
        ("customer@example", "https://example.org"),
        ("customer@example..org", "https://example.org"),
        ("customer@-example.org", "https://example.org"),
        ("customer@example-.org", "https://example.org"),
        ("customer@@example.org", "https://example.org"),
        (".customer@example.org", "https://example.org"),
        ("customer.@example.org", "https://example.org"),
        ("customer@example.org", "example.org"),
    ],
)
def test_registration_schema_rejects_invalid_email_or_website(
    email: str,
    website: str,
) -> None:
    with pytest.raises(ValidationError):
        RegistrationCreate(
            email=email,
            first_name="Casey",
            last_name="Customer",
            country_code="GB",
            company_website=website,
            terms_accepted=True,
        )


def test_registration_schema_normalizes_country_mobile_number() -> None:
    registration = RegistrationEmailOtpRequest(
        email="customer@example.org",
        first_name="Casey",
        last_name="Customer",
        country_code="GB",
        company_website="https://example.org",
        phone_number="+44 7911 123456",
        terms_accepted=True,
    )
    assert registration.phone_number == "+447911123456"


@pytest.mark.asyncio
async def test_pending_registration_persists_registration_fields() -> None:
    database = FakeDatabase()
    data = RegistrationCreate(
        email=" Customer@Example.Org ",
        first_name="Casey",
        last_name="Customer",
        country_code="GB",
        company_website="https://example.org",
        marketing_consent=True,
        terms_accepted=True,
    )

    await UserRepository(cast(Database, database)).create_pending_registration(
        data,
        terms_version="2026-01",
    )

    inserted = cast(dict[str, object], awaited_args(database["users"].insert_one)[0])
    assert inserted["normalized_email"] == "customer@example.org"
    assert inserted["country_code"] == "GB"
    assert inserted["marketing_consent"] is True
    assert inserted["marketing_consent_at"] is not None
    assert inserted["terms_accepted_at"] is not None
    assert inserted["terms_version"] == "2026-01"
    assert inserted["onboarding_status"] == "pending_email_verification"
    assert inserted["email_verified_at"] is None


@pytest.mark.asyncio
async def test_verification_create_and_invalidation_queries() -> None:
    database = FakeDatabase()
    repository = EmailVerificationTokenRepository(cast(Database, database))
    user_id = ObjectId()

    await repository.create(
        user_id=user_id,
        token_digest="a" * 64,
        expires_at=datetime.now(UTC) + timedelta(minutes=30),
    )

    inserted = cast(
        dict[str, object],
        awaited_args(database["email_verification_tokens"].insert_one)[0],
    )
    assert inserted["token_digest"] == "a" * 64
    assert inserted["purpose"] == "email_verification"
    assert inserted["consumed_at"] is None
    assert inserted["invalidated_at"] is None

    modified = await repository.invalidate_for_user(user_id)
    assert modified == 2
    query = cast(
        dict[str, object],
        awaited_args(database["email_verification_tokens"].update_many)[0],
    )
    assert query == {
        "user_id": user_id,
        "purpose": "email_verification",
        "consumed_at": None,
        "invalidated_at": None,
    }


@pytest.mark.asyncio
async def test_verification_atomic_consumption_query() -> None:
    database = FakeDatabase()
    repository = EmailVerificationTokenRepository(cast(Database, database))

    await repository.consume(token_digest="b" * 64)

    args = awaited_args(database["email_verification_tokens"].find_one_and_update)
    query = cast(dict[str, object], args[0])
    update = cast(dict[str, object], args[1])
    assert query["token_digest"] == "b" * 64
    assert query["purpose"] == "email_verification"
    assert query["consumed_at"] is None
    assert query["invalidated_at"] is None
    expires_filter = cast(dict[str, object], query["expires_at"])
    assert expires_filter["$gt"] is not None
    set_update = cast(dict[str, object], update["$set"])
    assert set(set_update) == {"consumed_at"}


@pytest.mark.asyncio
async def test_expired_consumed_or_invalidated_token_is_not_returned() -> None:
    database = FakeDatabase()
    database["email_verification_tokens"].find_one_and_update.return_value = None
    repository = EmailVerificationTokenRepository(cast(Database, database))

    assert await repository.consume(token_digest="c" * 64) is None


@pytest.mark.asyncio
async def test_mocked_concurrent_consumption_has_one_atomic_winner() -> None:
    # This verifies repository call behavior only. Real concurrent winning
    # must be verified against MongoDB, not by these AsyncMock tests.
    database = FakeDatabase()
    raw = {
        "_id": ObjectId(),
        "user_id": ObjectId(),
        "token_digest": "d" * 64,
        "purpose": VerificationPurpose.EMAIL_VERIFICATION.value,
        "created_at": datetime.now(UTC),
        "expires_at": datetime.now(UTC) + timedelta(minutes=30),
        "consumed_at": None,
        "invalidated_at": None,
    }
    database["email_verification_tokens"].find_one_and_update.side_effect = [
        raw,
        None,
    ]
    repository = EmailVerificationTokenRepository(cast(Database, database))

    first = await repository.consume(token_digest="d" * 64)
    second = await repository.consume(token_digest="d" * 64)

    assert first is not None
    assert second is None


@pytest.mark.asyncio
async def test_auth_audit_repository_does_not_persist_raw_token() -> None:
    database = FakeDatabase()
    repository = AuthAuditRepository(cast(Database, database))

    await repository.append(
        event_type=AuthAuditEventType.VERIFICATION_SUCCEEDED,
        outcome="success",
        request_id="request-123",
        normalized_email_hash="e" * 64,
        ip_hash="f" * 64,
        reason_code="email_verified",
    )

    inserted = cast(
        dict[str, object],
        awaited_args(database["auth_audit_events"].insert_one)[0],
    )
    assert set(inserted) >= {
        "event_type",
        "outcome",
        "normalized_email_hash",
        "ip_hash",
        "request_id",
        "created_at",
    }
    assert "verification_token" not in inserted
    assert "otp" not in inserted


@pytest.mark.asyncio
async def test_rate_limit_counter_uses_atomic_upsert() -> None:
    database = FakeDatabase()
    now = datetime.now(UTC)
    database["auth_rate_limits"].find_one_and_update.return_value = {
        "_id": ObjectId(),
        "scope": "registration",
        "identifier_hash": "1" * 64,
        "window_started_at": now,
        "expires_at": now + timedelta(minutes=15),
        "count": 1,
        "created_at": now,
        "updated_at": now,
    }
    repository = AuthRateLimitRepository(cast(Database, database))

    document, is_first = await repository.increment(
        scope="registration",
        identifier_hash="1" * 64,
        window_seconds=900,
    )

    assert document.count == 1
    assert is_first is True
    args = awaited_args(database["auth_rate_limits"].find_one_and_update)
    query = cast(dict[str, object], args[0])
    update = cast(dict[str, object], args[1])
    assert query["scope"] == "registration"
    assert query["identifier_hash"] == "1" * 64
    increment = cast(dict[str, object], update["$inc"])
    assert increment == {"count": 1}
    set_on_insert = cast(dict[str, object], update["$setOnInsert"])
    assert set(set_on_insert) == {"created_at"}


@pytest.mark.asyncio
async def test_rate_limit_upsert_duplicate_race_retries_atomic_increment() -> None:
    database = FakeDatabase()
    now = datetime.now(UTC)
    collection = database["auth_rate_limits"]
    collection.find_one_and_update.side_effect = [
        DuplicateKeyError("concurrent insert"),
        {
            "_id": ObjectId(),
            "scope": "registration",
            "identifier_hash": "1" * 64,
            "window_started_at": now,
            "expires_at": now + timedelta(minutes=15),
            "count": 2,
            "created_at": now,
            "updated_at": now,
        },
    ]
    repository = AuthRateLimitRepository(cast(Database, database))

    document, is_first = await repository.increment(
        scope="registration",
        identifier_hash="1" * 64,
        window_seconds=900,
    )

    assert document.count == 2
    assert is_first is False
    assert collection.find_one_and_update.await_count == 2
    first_call, retry_call = collection.find_one_and_update.await_args_list
    assert first_call.kwargs["upsert"] is True
    assert retry_call.kwargs.get("upsert") is None


def test_privacy_helpers_return_hex_digests_and_never_plaintext() -> None:
    email = "customer@example.org"
    token = "opaque-verification-token"

    email_hash = hmac_sha256("test-secret", "registration", email)
    token_hash = verification_token_digest("test-secret", token)

    assert len(email_hash) == len(token_hash) == 64
    assert email not in email_hash
    assert token not in token_hash


@pytest.mark.asyncio
async def test_mark_email_verified_uses_atomic_lifecycle_conditions() -> None:
    database = FakeDatabase()
    user_id = ObjectId()
    database["users"].find_one_and_update.return_value = {
        "_id": user_id,
        "email": "customer@example.org",
        "normalized_email": "customer@example.org",
        "full_name": "Casey Customer",
        "phone_number": None,
        "avatar_url": None,
        "email_verified_at": datetime.now(UTC),
        "phone_verified_at": None,
        "status": "active",
        "onboarding_status": "pending_phone_verification",
        "last_login_at": None,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
        "deleted_at": None,
    }

    updated = await UserRepository(cast(Database, database)).mark_email_verified(
        user_id,
        expected_email="customer@example.org",
    )

    assert updated is not None
    args = awaited_args(database["users"].find_one_and_update)
    query = cast(dict[str, object], args[0])
    update = cast(dict[str, object], args[1])
    assert query == {
        "_id": user_id,
        "normalized_email": "customer@example.org",
        "status": UserStatus.PENDING.value,
        "deleted_at": None,
        "email_verified_at": None,
        "onboarding_status": OnboardingStatus.PENDING_EMAIL_VERIFICATION.value,
    }
    set_update = cast(dict[str, object], update["$set"])
    assert set_update["onboarding_status"] == (
        OnboardingStatus.PENDING_PHONE_VERIFICATION.value
    )
    assert set_update["email_verified_at"] is not None


@pytest.mark.asyncio
async def test_phone_verification_is_conditioned_on_current_phone_number() -> None:
    database = FakeDatabase()
    user_id = ObjectId()

    await UserRepository(cast(Database, database)).mark_phone_verified(
        user_id,
        expected_phone_number="+447911123456",
    )

    query = cast(
        dict[str, object],
        awaited_args(database["users"].find_one_and_update)[0],
    )
    assert query["phone_number"] == "+447911123456"
    assert query["phone_verified_at"] is None
    assert query["onboarding_status"] == (
        OnboardingStatus.PENDING_PHONE_VERIFICATION.value
    )
    assert query["status"] == UserStatus.PENDING.value
    assert query["email_verified_at"] == {"$ne": None}
    assert query["deleted_at"] is None


@pytest.mark.asyncio
async def test_login_update_is_conditioned_on_verified_completed_identity() -> None:
    database = FakeDatabase()
    user_id = ObjectId()

    await UserRepository(cast(Database, database)).record_login(
        user_id,
        expected_email="customer@example.org",
    )

    query = cast(
        dict[str, object], awaited_args(database["users"].find_one_and_update)[0]
    )
    assert query["normalized_email"] == "customer@example.org"
    assert query["email_verified_at"] == {"$ne": None}
    assert query["onboarding_status"] == OnboardingStatus.COMPLETED.value


@pytest.mark.asyncio
async def test_email_change_clears_verification_and_invalidates_tokens() -> None:
    database = FakeDatabase()
    user_id = ObjectId()
    now = datetime.now(UTC)
    database["users"].find_one.return_value = {
        "_id": user_id,
        "email": "old@example.org",
        "normalized_email": "old@example.org",
        "full_name": "Casey Customer",
        "phone_number": None,
        "avatar_url": None,
        "email_verified_at": now,
        "phone_verified_at": None,
        "status": "active",
        "onboarding_status": "completed",
        "last_login_at": None,
        "created_at": now,
        "updated_at": now,
        "deleted_at": None,
    }
    database["users"].find_one_and_update.return_value = {
        "_id": user_id,
        "email": "new@example.org",
        "normalized_email": "new@example.org",
        "full_name": "Casey Customer",
        "phone_number": None,
        "avatar_url": None,
        "email_verified_at": None,
        "phone_verified_at": None,
        "status": "active",
        "onboarding_status": "pending_email_verification",
        "last_login_at": None,
        "created_at": now,
        "updated_at": now,
        "deleted_at": None,
    }

    updated = await UserRepository(cast(Database, database)).update(
        user_id,
        UserUpdate(email="new@example.org"),
    )

    assert updated is not None
    args = awaited_args(database["users"].find_one_and_update)
    query = cast(dict[str, object], args[0])
    update = cast(dict[str, object], args[1])
    assert query["status"] == UserStatus.ACTIVE.value
    set_update = cast(dict[str, object], update["$set"])
    assert set_update["normalized_email"] == "new@example.org"
    assert set_update["email_verified_at"] is None
    assert set_update["phone_verified_at"] is None
    assert set_update["onboarding_status"] == (
        OnboardingStatus.PENDING_EMAIL_VERIFICATION.value
    )

    invalidate_args = awaited_args(database["email_verification_tokens"].update_many)
    invalidate_query = cast(dict[str, object], invalidate_args[0])
    assert invalidate_query["user_id"] == user_id
    assert invalidate_query["consumed_at"] is None
    assert invalidate_query["invalidated_at"] is None
    session_invalidation = awaited_args(database["auth_sessions"].update_many)
    assert session_invalidation[0] == {"user_id": user_id, "revoked_at": None}
    session_changes = cast(dict[str, object], session_invalidation[1])
    session_values = cast(dict[str, object], session_changes["$set"])
    assert session_values["revoked_reason"] == "identity_changed"


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "new@example.org", "status": "suspended"},
        {"email": "new@example.org", "onboarding_status": "completed"},
        {"email": "new@example.org", "email_verified_at": "2026-01-01T00:00:00Z"},
    ],
)
def test_user_update_rejects_authorization_and_verification_fields(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        UserUpdate.model_validate(payload)


@pytest.mark.asyncio
async def test_same_email_update_preserves_verification() -> None:
    database = FakeDatabase()
    user_id = ObjectId()
    now = datetime.now(UTC)
    database["users"].find_one.return_value = {
        "_id": user_id,
        "email": "customer@example.org",
        "normalized_email": "customer@example.org",
        "full_name": "Casey Customer",
        "email_verified_at": now,
        "phone_verified_at": None,
        "status": "active",
        "onboarding_status": "completed",
        "phone_number": None,
        "avatar_url": None,
        "last_login_at": None,
        "created_at": now,
        "updated_at": now,
        "deleted_at": None,
    }
    database["users"].find_one_and_update.return_value = {
        "_id": user_id,
        "email": "customer@example.org",
        "normalized_email": "customer@example.org",
        "full_name": "Casey Customer",
        "email_verified_at": now,
        "phone_verified_at": None,
        "status": "active",
        "onboarding_status": "completed",
        "phone_number": None,
        "avatar_url": None,
        "last_login_at": None,
        "created_at": now,
        "updated_at": now,
        "deleted_at": None,
    }

    updated = await UserRepository(cast(Database, database)).update(
        user_id,
        UserUpdate(email=" CUSTOMER@EXAMPLE.ORG "),
    )

    assert updated is not None
    update_args = awaited_args(database["users"].find_one_and_update)
    query = cast(dict[str, object], update_args[0])
    update = cast(dict[str, object], update_args[1])
    set_update = cast(dict[str, object], update["$set"])
    assert "email_verified_at" not in set_update
    assert "phone_verified_at" not in set_update
    assert "onboarding_status" not in set_update
    assert "normalized_email" not in query
