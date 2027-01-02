"""MongoDB Atlas / replica-set connection, schema validators, and indexes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, IndexModel
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid, OperationFailure

from app.config import Settings


def utc_now() -> datetime:
    return datetime.now(UTC)


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class MongoDatabase:
    """Thin async PyMongo wrapper with TLS and transaction support."""

    def __init__(
        self, settings: Settings, *, uri_override: SecretStr | None = None
    ) -> None:
        secret_uri = uri_override or settings.mongodb_uri
        if secret_uri is None:
            raise RuntimeError("MONGODB_URI is not configured")
        uri = secret_uri.get_secret_value()
        uses_tls = uri.startswith("mongodb+srv://") or "tls=true" in uri.lower()
        self._client: AsyncMongoClient[dict[str, Any]] = AsyncMongoClient(
            uri,
            tls=uses_tls,
            tz_aware=True,
            maxPoolSize=settings.mongodb_max_pool_size,
            minPoolSize=settings.mongodb_min_pool_size,
            waitQueueTimeoutMS=settings.mongodb_wait_queue_timeout_ms,
            serverSelectionTimeoutMS=settings.mongodb_server_selection_timeout_ms,
            connectTimeoutMS=settings.mongodb_connect_timeout_ms,
            socketTimeoutMS=settings.mongodb_socket_timeout_ms,
        )
        self._database_name = settings.mongodb_database

    @property
    def client(self) -> AsyncMongoClient[dict[str, Any]]:
        return self._client

    @property
    def db(self) -> AsyncDatabase[dict[str, Any]]:
        return self._client[self._database_name]

    async def ping(self) -> None:
        await self._client.admin.command("ping")

    async def close(self) -> None:
        await self._client.close()

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncClientSession]:
        async with self._client.start_session() as session:
            async with await session.start_transaction():
                yield session


COLLECTION_VALIDATORS: dict[str, dict[str, Any]] = {
    "users": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "email",
                "email_hash",
                "email_verified",
                "phone_number",
                "phone_hash",
                "phone_verified",
                "first_name",
                "last_name",
                "full_name",
                "country_code",
                "company_website",
                "marketing_consent",
                "terms_accepted_at",
                "terms_version",
                "status",
                "created_at",
                "updated_at",
            ],
            "additionalProperties": False,
            "properties": {
                "_id": {"bsonType": "string"},
                "email": {"bsonType": "string"},
                "email_hash": {"bsonType": "string"},
                "email_verified": {"bsonType": "bool"},
                "phone_number": {"bsonType": "string"},
                "phone_hash": {"bsonType": "string"},
                "phone_verified": {"bsonType": "bool"},
                "first_name": {"bsonType": "string"},
                "last_name": {"bsonType": "string"},
                "full_name": {"bsonType": "string"},
                "country_code": {"bsonType": "string"},
                "company_website": {"bsonType": "string"},
                "marketing_consent": {"bsonType": "bool"},
                "terms_accepted_at": {"bsonType": "date"},
                "terms_version": {"bsonType": "string"},
                "status": {"enum": ["active", "suspended"]},
                "created_at": {"bsonType": "date"},
                "updated_at": {"bsonType": "date"},
            },
        }
    },
    "pending_registrations": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "registration_token_hash",
                "email",
                "email_hash",
                "first_name",
                "last_name",
                "country_code",
                "company_website",
                "marketing_consent",
                "terms_accepted_at",
                "terms_version",
                "email_verified",
                "phone_verified",
                "created_at",
                "updated_at",
                "expires_at",
            ],
            "additionalProperties": False,
            "properties": {
                "_id": {"bsonType": "string"},
                "registration_token_hash": {"bsonType": "string"},
                "email": {"bsonType": "string"},
                "email_hash": {"bsonType": "string"},
                "first_name": {"bsonType": "string"},
                "last_name": {"bsonType": "string"},
                "country_code": {"bsonType": "string"},
                "company_website": {"bsonType": "string"},
                "marketing_consent": {"bsonType": "bool"},
                "terms_accepted_at": {"bsonType": "date"},
                "terms_version": {"bsonType": "string"},
                "email_verified": {"bsonType": "bool"},
                "email_verified_at": {"bsonType": ["date", "null"]},
                "phone_number": {"bsonType": ["string", "null"]},
                "phone_hash": {"bsonType": ["string", "null"]},
                "phone_verified": {"bsonType": "bool"},
                "phone_verified_at": {"bsonType": ["date", "null"]},
                "email_challenge_id": {"bsonType": ["string", "null"]},
                "phone_challenge_id": {"bsonType": ["string", "null"]},
                "created_at": {"bsonType": "date"},
                "updated_at": {"bsonType": "date"},
                "expires_at": {"bsonType": "date"},
            },
        }
    },
    "otp_challenges": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "purpose",
                "channel",
                "identity_hash",
                "code_hmac",
                "attempts",
                "max_attempts",
                "resend_count",
                "resend_available_at",
                "created_at",
                "expires_at",
            ],
            "additionalProperties": False,
            "properties": {
                "_id": {"bsonType": "string"},
                "purpose": {
                    "enum": [
                        "registration_email",
                        "registration_phone",
                        "login_email",
                        "login_phone",
                        "step_up_email",
                        "step_up_phone",
                        "contact_change_email",
                        "contact_change_phone",
                    ]
                },
                "channel": {"enum": ["email", "phone"]},
                "identity_hash": {"bsonType": "string"},
                "code_hmac": {"bsonType": "string"},
                "attempts": {"bsonType": "int"},
                "max_attempts": {"bsonType": "int"},
                "resend_count": {"bsonType": "int"},
                "resend_available_at": {"bsonType": "date"},
                "consumed_at": {"bsonType": ["date", "null"]},
                "invalidated_at": {"bsonType": ["date", "null"]},
                "pending_registration_id": {"bsonType": ["string", "null"]},
                "user_id": {"bsonType": ["string", "null"]},
                "contact_change_id": {"bsonType": ["string", "null"]},
                "ip_hash": {"bsonType": ["string", "null"]},
                "user_agent": {"bsonType": ["string", "null"]},
                "created_at": {"bsonType": "date"},
                "expires_at": {"bsonType": "date"},
            },
        }
    },
    "sessions": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "user_id",
                "refresh_token_hash",
                "device_label",
                "ip_hash",
                "last_seen_at",
                "last_reauth_at",
                "created_at",
                "expires_at",
            ],
            "additionalProperties": False,
            "properties": {
                "_id": {"bsonType": "string"},
                "user_id": {"bsonType": "string"},
                "refresh_token_hash": {"bsonType": "string"},
                "device_label": {"bsonType": "string"},
                "user_agent": {"bsonType": ["string", "null"]},
                "ip_hash": {"bsonType": "string"},
                "revoked_at": {"bsonType": ["date", "null"]},
                "revoke_reason": {"bsonType": ["string", "null"]},
                "last_seen_at": {"bsonType": "date"},
                "last_reauth_at": {"bsonType": "date"},
                "created_at": {"bsonType": "date"},
                "expires_at": {"bsonType": "date"},
            },
        }
    },
    "contact_change_requests": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "user_id",
                "channel",
                "new_value_encrypted",
                "new_value_hash",
                "challenge_id",
                "created_at",
                "expires_at",
            ],
            "additionalProperties": False,
            "properties": {
                "_id": {"bsonType": "string"},
                "user_id": {"bsonType": "string"},
                "channel": {"enum": ["email", "phone"]},
                "new_value_encrypted": {"bsonType": "string"},
                "new_value_hash": {"bsonType": "string"},
                "challenge_id": {"bsonType": "string"},
                "completed_at": {"bsonType": ["date", "null"]},
                "cancelled_at": {"bsonType": ["date", "null"]},
                "created_at": {"bsonType": "date"},
                "expires_at": {"bsonType": "date"},
            },
        }
    },
    "communication_outbox": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "job_type",
                "channel",
                "recipient_encrypted",
                "payload_encrypted",
                "status",
                "attempts",
                "max_attempts",
                "next_attempt_at",
                "idempotency_key",
                "created_at",
                "updated_at",
                "expires_at",
            ],
            "additionalProperties": False,
            "properties": {
                "_id": {"bsonType": "string"},
                "job_type": {"enum": ["otp", "security_notice"]},
                "channel": {"enum": ["email", "phone"]},
                "recipient_encrypted": {"bsonType": "string"},
                "payload_encrypted": {"bsonType": "string"},
                "status": {"enum": ["queued", "processing", "sent", "failed"]},
                "attempts": {"bsonType": "int"},
                "max_attempts": {"bsonType": "int"},
                "next_attempt_at": {"bsonType": "date"},
                "lease_expires_at": {"bsonType": ["date", "null"]},
                "worker_id": {"bsonType": ["string", "null"]},
                "idempotency_key": {"bsonType": "string"},
                "provider": {"bsonType": ["string", "null"]},
                "provider_reference": {"bsonType": ["string", "null"]},
                "last_error": {"bsonType": ["string", "null"]},
                "sent_at": {"bsonType": ["date", "null"]},
                "created_at": {"bsonType": "date"},
                "updated_at": {"bsonType": "date"},
                "expires_at": {"bsonType": "date"},
            },
        }
    },
    "auth_audit_events": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "event_type",
                "outcome",
                "created_at",
            ],
            "additionalProperties": False,
            "properties": {
                "_id": {"bsonType": "string"},
                "user_id": {"bsonType": ["string", "null"]},
                "session_id": {"bsonType": ["string", "null"]},
                "event_type": {"bsonType": "string"},
                "outcome": {"enum": ["success", "failure"]},
                "channel": {"bsonType": ["string", "null"]},
                "device_label": {"bsonType": ["string", "null"]},
                "ip_hash": {"bsonType": ["string", "null"]},
                "detail": {"bsonType": ["string", "null"]},
                "created_at": {"bsonType": "date"},
            },
        }
    },
    "rate_limits": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["_id", "key", "count", "expires_at"],
            "additionalProperties": False,
            "properties": {
                "_id": {"bsonType": "string"},
                "key": {"bsonType": "string"},
                "count": {"bsonType": "int"},
                "expires_at": {"bsonType": "date"},
            },
        }
    },
}

COLLECTION_INDEXES: dict[str, list[IndexModel]] = {
    "users": [
        IndexModel(
            [("email_hash", ASCENDING)], unique=True, name="users_email_hash_uq"
        ),
        IndexModel(
            [("phone_hash", ASCENDING)], unique=True, name="users_phone_hash_uq"
        ),
    ],
    "pending_registrations": [
        IndexModel(
            [("registration_token_hash", ASCENDING)],
            unique=True,
            name="pending_registrations_token_uq",
        ),
        IndexModel([("email_hash", ASCENDING)], name="pending_registrations_email_idx"),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="pending_registrations_ttl",
        ),
    ],
    "otp_challenges": [
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="otp_challenges_ttl",
        ),
        IndexModel(
            [
                ("purpose", ASCENDING),
                ("identity_hash", ASCENDING),
                ("consumed_at", ASCENDING),
                ("created_at", DESCENDING),
            ],
            name="otp_challenges_lookup_idx",
        ),
        IndexModel(
            [("pending_registration_id", ASCENDING), ("purpose", ASCENDING)],
            name="otp_challenges_reg_idx",
        ),
    ],
    "sessions": [
        IndexModel(
            [("refresh_token_hash", ASCENDING)],
            unique=True,
            name="sessions_refresh_hash_uq",
        ),
        IndexModel(
            [
                ("user_id", ASCENDING),
                ("revoked_at", ASCENDING),
                ("created_at", DESCENDING),
            ],
            name="sessions_user_idx",
        ),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="sessions_ttl",
        ),
    ],
    "contact_change_requests": [
        IndexModel(
            [
                ("user_id", ASCENDING),
                ("channel", ASCENDING),
                ("created_at", DESCENDING),
            ],
            name="contact_change_user_idx",
        ),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="contact_change_ttl",
        ),
    ],
    "communication_outbox": [
        IndexModel(
            [("idempotency_key", ASCENDING)],
            unique=True,
            name="communication_outbox_idem_uq",
        ),
        IndexModel(
            [
                ("status", ASCENDING),
                ("next_attempt_at", ASCENDING),
                ("lease_expires_at", ASCENDING),
            ],
            name="communication_outbox_poll_idx",
        ),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            partialFilterExpression={"status": {"$in": ["sent", "failed"]}},
            name="communication_outbox_ttl",
        ),
    ],
    "auth_audit_events": [
        IndexModel(
            [("user_id", ASCENDING), ("created_at", DESCENDING)],
            name="auth_audit_user_idx",
        ),
        IndexModel(
            [("event_type", ASCENDING), ("created_at", DESCENDING)],
            name="auth_audit_event_idx",
        ),
    ],
    "rate_limits": [
        IndexModel([("key", ASCENDING)], unique=True, name="rate_limits_key_uq"),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="rate_limits_ttl",
        ),
    ],
}


async def ensure_auth_schema(db: AsyncDatabase[dict[str, Any]]) -> None:
    """Create collections, strict validators, and indexes idempotently."""
    existing = set(await db.list_collection_names())
    for name, validator in COLLECTION_VALIDATORS.items():
        if name not in existing:
            try:
                await db.create_collection(
                    name,
                    validator=validator,
                    validationLevel="strict",
                    validationAction="error",
                )
            except CollectionInvalid:
                pass
        else:
            try:
                await db.command(
                    {
                        "collMod": name,
                        "validator": validator,
                        "validationLevel": "strict",
                        "validationAction": "error",
                    }
                )
            except OperationFailure:
                # Roles without collMod still work if schema already exists.
                pass

    for name, indexes in COLLECTION_INDEXES.items():
        if indexes:
            await db[name].create_indexes(indexes)
