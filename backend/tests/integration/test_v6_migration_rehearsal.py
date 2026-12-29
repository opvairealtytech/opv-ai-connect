"""Opt-in V5-to-V6 migration rehearsal on a disposable local MongoDB replica set."""

from __future__ import annotations

import json
import secrets
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio
from bson import ObjectId, json_util
from pymongo import AsyncMongoClient
from pymongo.errors import WriteError

from app.db.base import utc_now
from app.db.initialization import (
    COLLECTION_VALIDATORS,
    INDEX_DEFINITIONS,
    SCHEMA_KEY,
    SCHEMA_VERSION,
    SCHEMA_VERSION_COLLECTION,
    initialize_database,
)
from tests.integration import test_local_replica_set as local
from tests.integration.replica_set import disposable_database

pytestmark = local.pytestmark


@pytest_asyncio.fixture
async def rehearsal_db() -> AsyncIterator[tuple[AsyncMongoClient[Any], Any, str]]:
    async with disposable_database(f"opv_v6_rehearsal_{secrets.token_hex(6)}") as db:
        yield db.client, db, db.name


@pytest.mark.asyncio
async def test_v5_to_v6_migration_rehearsal_idempotency_and_validators(
    rehearsal_db: tuple[AsyncMongoClient[Any], Any, str],
) -> None:
    _client, db, _db_name = rehearsal_db
    now = utc_now()

    # Seed synthetic V5 state including a legacy user missing onboarding_status
    # and marketing_consent, plus an existing active user and session.
    legacy_user_id = ObjectId()
    active_user_id = ObjectId()
    org_id = ObjectId()
    session_id = ObjectId()

    await db[SCHEMA_VERSION_COLLECTION].insert_one(
        {"_id": SCHEMA_KEY, "version": 5, "applied_at": now}
    )
    await db["users"].insert_many(
        [
            {
                "_id": legacy_user_id,
                "email": "legacy@example.org",
                "normalized_email": "legacy@example.org",
                "full_name": "Legacy Account",
                "phone_number": None,
                "avatar_url": None,
                "email_verified_at": None,
                "phone_verified_at": None,
                "status": "active",
                "last_login_at": None,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            },
            {
                "_id": active_user_id,
                "email": "active@example.org",
                "normalized_email": "active@example.org",
                "full_name": "Active Account",
                "phone_number": "+447911123456",
                "avatar_url": None,
                "email_verified_at": now,
                "phone_verified_at": now,
                "status": "active",
                "onboarding_status": "completed",
                "marketing_consent": True,
                "last_login_at": now,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            },
        ]
    )
    await db["organizations"].insert_one(
        {
            "_id": org_id,
            "name": "Synthetic Realty",
            "slug": "synthetic-realty",
            "timezone": "UTC",
            "status": "active",
            "created_by": active_user_id,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
    )
    await db["auth_sessions"].insert_one(
        {
            "_id": session_id,
            "user_id": active_user_id,
            "refresh_generation": 0,
            "refresh_token_digest": "a" * 64,
            "identity_digest": "b" * 64,
            "created_at": now,
            "expires_at": now + timedelta(days=7),
            "last_used_at": now,
            "revoked_at": None,
            "revoked_reason": None,
        }
    )

    # First apply: V5 -> V6
    await initialize_database(db, apply=True)
    # Second apply: verify idempotency
    await initialize_database(db, apply=True)

    # 1. Schema version updated to 6.
    version_doc = await db[SCHEMA_VERSION_COLLECTION].find_one({"_id": SCHEMA_KEY})
    assert version_doc is not None
    assert version_doc["version"] == SCHEMA_VERSION == 6

    # 2. Legacy account backfilled safely; active user preserved unchanged.
    legacy = await db["users"].find_one({"_id": legacy_user_id})
    active = await db["users"].find_one({"_id": active_user_id})
    assert legacy is not None
    assert legacy["onboarding_status"] == "legacy"
    assert legacy["marketing_consent"] is False
    assert active is not None
    assert active["onboarding_status"] == "completed"
    assert active["marketing_consent"] is True

    # 3. Existing org and session preserved.
    assert await db["organizations"].find_one({"_id": org_id}) is not None
    assert await db["auth_sessions"].find_one({"_id": session_id}) is not None

    # 4. Every declared collection and index exists.
    collections = set(await db.list_collection_names())
    assert set(COLLECTION_VALIDATORS.keys()).issubset(collections)
    for index in INDEX_DEFINITIONS:
        info = await db[index.collection].index_information()
        assert index.name in info, f"Missing index {index.name} on {index.collection}"

    # 5. Strict V6 validator accepts valid documents with new fields and rejects
    # invalid documents.
    await db["auth_contact_change_challenges"].insert_one(
        {
            "_id": ObjectId(),
            "challenge_id": "c" * 32,
            "user_id": active_user_id,
            "purpose": "email",
            "operation_id": "o" * 32,
            "stage": "new",
            "current_identity_hash": "a" * 64,
            "target_identity_hash": "b" * 64,
            "target_identity_encrypted": "enc",
            "otp_digest": "d" * 64,
            "attempt_count": 0,
            "created_at": now,
            "expires_at": now + timedelta(minutes=5),
            "consumed_at": now,
            "invalidated_at": None,
            "completed_at": now,
        }
    )
    with pytest.raises(WriteError):
        await db["auth_contact_change_challenges"].insert_one(
            {
                "_id": ObjectId(),
                "challenge_id": "short",
                "user_id": active_user_id,
                "purpose": "email",
                "operation_id": "o" * 32,
                "stage": "new",
                "current_identity_hash": "not-hex",
                "target_identity_hash": "b" * 64,
                "target_identity_encrypted": None,
                "otp_digest": "d" * 64,
                "attempt_count": 0,
                "created_at": now,
                "expires_at": now + timedelta(minutes=5),
                "consumed_at": None,
                "invalidated_at": None,
                "completed_at": None,
            }
        )

    await db["auth_sessions"].update_one(
        {"_id": session_id},
        {"$set": {"last_reauthenticated_at": now}},
    )
    with pytest.raises(WriteError):
        await db["auth_sessions"].insert_one(
            {
                "_id": ObjectId(),
                "user_id": active_user_id,
                "refresh_generation": 0,
                "refresh_token_digest": "e" * 64,
                "identity_digest": "b" * 64,
                "created_at": now,
                "expires_at": now + timedelta(days=1),
                "last_used_at": now,
                "revoked_at": None,
                "revoked_reason": None,
                "unexpected_field": "rejected",
            }
        )


@pytest.mark.asyncio
async def test_local_backup_and_restore_roundtrip(
    rehearsal_db: tuple[AsyncMongoClient[Any], Any, str],
) -> None:
    _, db, db_name = rehearsal_db
    restore_name = f"{db_name}_restore"
    now = utc_now()

    async with disposable_database(restore_name) as restore_db:
        await initialize_database(db, apply=True)
        user_id = ObjectId()
        await db["users"].insert_one(
            {
                "_id": user_id,
                "email": "backup@example.org",
                "normalized_email": "backup@example.org",
                "full_name": "Backup User",
                "phone_number": "+447911123457",
                "avatar_url": None,
                "email_verified_at": now,
                "phone_verified_at": now,
                "status": "active",
                "onboarding_status": "completed",
                "marketing_consent": False,
                "last_login_at": None,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            }
        )

        # Export all documents using Extended JSON (preserving ObjectId & UTC dates).
        snapshot: dict[str, str] = {}
        for name in sorted(await db.list_collection_names()):
            docs = await db[name].find({}).to_list(length=None)
            snapshot[name] = json_util.dumps(docs)

        # Restore schema + documents into a separate isolated database.
        await initialize_database(restore_db, apply=True)
        for name, payload in snapshot.items():
            if name == SCHEMA_VERSION_COLLECTION:
                continue
            restored_docs = json_util.loads(payload)
            if isinstance(restored_docs, list) and restored_docs:
                await restore_db[name].insert_many(restored_docs)

        restored_user = await restore_db["users"].find_one({"_id": user_id})
        assert restored_user is not None
        assert restored_user["normalized_email"] == "backup@example.org"
        assert restored_user["onboarding_status"] == "completed"
        assert isinstance(json.loads(snapshot["users"]), list)
