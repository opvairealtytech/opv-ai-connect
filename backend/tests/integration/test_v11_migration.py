"""V11 additive COM-6 migration and replica-set webhook transaction tests."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from bson import ObjectId
from fastapi import FastAPI
from pydantic import SecretStr
from pymongo.errors import OperationFailure

from app.api.v1.webhooks import router as webhooks_router
from app.core.config import Settings
from app.core.v8_target import V11_MIGRATION_USER, approved_atlas_uri_for_user
from app.db.base import utc_now
from app.db.initialization import COLLECTION_VALIDATORS
from app.db.migration_v8 import MigrationConflict
from app.db.migration_v9 import SCHEMA_KEY, SCHEMA_VERSION_COLLECTION, migrate_v9
from app.db.migration_v10 import migrate_v10
from app.db.migration_v11 import (
    V11_OUTBOX_COLLECTIONS,
    V11_WEBHOOK_COLLECTION,
    PlanV11,
    inspect_v11,
    migrate_v11,
)
from app.modules.communication.metrics import CommunicationMetrics
from scripts.migrate_v11 import main as migrate_v11_cli
from scripts.rehearse_migration_v11 import main as rehearse_v11_cli
from tests.integration import test_h2_agents_http as h2
from tests.integration import test_local_replica_set as local

pytestmark = h2.pytestmark
rs_db = local.rs_db
api = h2.api


def _strip_provider_fields(validator: dict[str, Any]) -> dict[str, Any]:
    """Simulate a pre-COM-6 V10 outbox validator without provider_* fields."""
    copy = deepcopy(validator)
    props = copy["$jsonSchema"]["properties"]
    for key in (
        "provider_reference",
        "provider_status",
        "provider_event_id",
        "provider_event_at",
        "provider_event_rank",
    ):
        props.pop(key, None)
    return copy


async def _prepare_pre_com6_v10_db(api_fixture: Any) -> tuple[Any, Any, Any]:
    """Create a V10 database matching the actual pre-COM-6 Atlas state."""
    client, root, db, _org = api_fixture
    await migrate_v9(db, confirm_target=db.name)
    await migrate_v10(db, confirm_target=db.name)

    # Remove provider_webhook_events and revert outbox validators to pre-COM-6 V10.
    await db[V11_WEBHOOK_COLLECTION].drop()
    for col in V11_OUTBOX_COLLECTIONS:
        info = [row async for row in await db.list_collections(filter={"name": col})][0]
        old_val = _strip_provider_fields(info["options"]["validator"])
        await db.command(
            {
                "collMod": col,
                "validator": old_val,
                "validationLevel": "strict",
                "validationAction": "error",
            }
        )
    return client, root, db


def _sign(secret: str, event_id: str, ts: str, raw: bytes) -> dict[str, str]:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = event_id.encode("ascii") + b"." + ts.encode("ascii") + b"." + raw
    sig = (
        "v1,"
        + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    )
    return {
        "svix-id": event_id,
        "svix-timestamp": ts,
        "svix-signature": sig,
        "content-type": "application/json",
    }


async def test_v11_migrates_pre_com6_v10_preserving_data_and_idempotency(
    api: Any,
) -> None:
    _client, _root, db = await _prepare_pre_com6_v10_db(api)
    now = utc_now()
    user_id = ObjectId()
    existing_outbox_id = ObjectId()
    await db["auth_otp_delivery_outbox"].insert_one(
        {
            "_id": existing_outbox_id,
            "challenge_id": "c" * 32,
            "generation": 1,
            "user_id": user_id,
            "channel": "email",
            "purpose": "login_email",
            "identity_digest": "a" * 64,
            "encrypted_identity": None,
            "encrypted_registration": None,
            "otp_digest": None,
            "encrypted_code": None,
            "request_id": "req-v10",
            "ip_hash": "b" * 64,
            "stage": "delivery",
            "status": "sent",
            "delivery_attempts": 1,
            "available_at": now,
            "expires_at": now + timedelta(minutes=10),
            "lease_until": None,
            "lease_token": None,
            "delivered_at": None,
            "last_error_code": None,
            "created_at": now,
            "updated_at": now,
        }
    )

    plan = await inspect_v11(db)
    assert plan.version == 10
    assert plan.create_collections == (V11_WEBHOOK_COLLECTION,)
    assert set(plan.missing_indexes) == {
        "provider_webhook_events_provider_event_uq",
        "provider_webhook_events_received_ttl",
    }
    assert set(plan.update_validators) == set(V11_OUTBOX_COLLECTIONS)

    await migrate_v11(db, confirm_target=db.name)

    # Marker updated only after migration; existing data preserved.
    marker = await db[SCHEMA_VERSION_COLLECTION].find_one({"_id": SCHEMA_KEY})
    assert marker is not None and marker["version"] == 11
    assert "v11_migration" not in marker
    preserved = await db["auth_otp_delivery_outbox"].find_one(
        {"_id": existing_outbox_id}
    )
    assert preserved is not None and preserved["challenge_id"] == "c" * 32

    # Indexes created with expected options.
    wh_indexes = {
        idx["name"]: idx
        async for idx in await db[V11_WEBHOOK_COLLECTION].list_indexes()
    }
    assert wh_indexes["provider_webhook_events_provider_event_uq"]["unique"] is True
    assert "expireAfterSeconds" in wh_indexes["provider_webhook_events_received_ttl"]

    # Validator compatibility: accepts provider_* fields, rejects unknown fields.
    await db["auth_otp_delivery_outbox"].update_one(
        {"_id": existing_outbox_id},
        {"$set": {"provider_reference": "ref-v11", "provider_status": "accepted"}},
    )
    with pytest.raises(OperationFailure):
        await db["auth_otp_delivery_outbox"].update_one(
            {"_id": existing_outbox_id},
            {"$set": {"unexpected_extra_field": "nope"}},
        )

    # Repeated migration is idempotent.
    await migrate_v11(db, confirm_target=db.name)
    assert await inspect_v11(db) == PlanV11(11, (), (), ())


async def test_v11_resumes_partial_failure_and_handles_fresh_v10_db(api: Any) -> None:
    _client, _root, db = await _prepare_pre_com6_v10_db(api)

    # Simulate partial failure: marker in_progress, webhook collection created
    # without indexes, validators not yet updated.
    await db[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY, "version": 10},
        {"$set": {"v11_migration": "in_progress"}},
    )
    await db.create_collection(
        V11_WEBHOOK_COLLECTION,
        validator=COLLECTION_VALIDATORS[V11_WEBHOOK_COLLECTION],
        validationLevel="strict",
        validationAction="error",
    )
    await migrate_v11(db, confirm_target=db.name)
    assert await inspect_v11(db) == PlanV11(11, (), (), ())


async def test_v11_fresh_v10_db_already_having_com6_additions(api: Any) -> None:
    _client, _root, db, _org = api
    await migrate_v9(db, confirm_target=db.name)
    await migrate_v10(db, confirm_target=db.name)

    # Fresh DB already has provider_webhook_events & updated outbox validators at V10.
    plan = await inspect_v11(db)
    assert plan == PlanV11(10, (), (), ())
    await migrate_v11(db, confirm_target=db.name)
    assert await inspect_v11(db) == PlanV11(11, (), (), ())


async def test_v11_rejects_unauthorized_execution(api: Any) -> None:
    _client, _root, db = await _prepare_pre_com6_v10_db(api)

    with pytest.raises(MigrationConflict):
        await migrate_v11(db, confirm_target="wrong_db")

    # Wrong migration user / cluster rejected by URI validator.
    with pytest.raises(SystemExit):
        approved_atlas_uri_for_user(
            "mongodb+srv://opv_migration_v10_dev:secret@opv-connect-dev.50wow18.mongodb.net/opv_ai_connect_dev",
            V11_MIGRATION_USER,
        )

    with pytest.raises(SystemExit):
        migrate_v11_cli(["--apply", "--confirm-target", "opv_ai_connect_dev"])

    with pytest.raises(SystemExit):
        rehearse_v11_cli(
            [
                "--apply",
                "--database",
                "opv_ai_connect_dev",
                "--confirm-target",
                "opv_ai_connect_dev",
            ]
        )


async def test_v11_real_replica_set_webhook_transaction_and_dedup(api: Any) -> None:
    _client, _root, db, _org = api
    await migrate_v9(db, confirm_target=db.name)
    await migrate_v10(db, confirm_target=db.name)
    await migrate_v11(db, confirm_target=db.name)

    now = utc_now()
    outbox_id = ObjectId()
    await db["auth_otp_delivery_outbox"].insert_one(
        {
            "_id": outbox_id,
            "challenge_id": "d" * 32,
            "generation": 1,
            "user_id": ObjectId(),
            "channel": "email",
            "purpose": "login_email",
            "identity_digest": "e" * 64,
            "encrypted_identity": None,
            "encrypted_registration": None,
            "otp_digest": None,
            "encrypted_code": None,
            "request_id": "req-rs-wh",
            "ip_hash": "f" * 64,
            "stage": "delivery",
            "status": "sent",
            "delivery_attempts": 1,
            "available_at": now,
            "expires_at": now + timedelta(minutes=10),
            "lease_until": None,
            "lease_token": None,
            "delivered_at": None,
            "last_error_code": None,
            "provider_reference": "ref-rs-tx",
            "provider_status": "accepted",
            "provider_event_rank": 10,
            "created_at": now,
            "updated_at": now,
        }
    )

    secret = "whsec_" + base64.b64encode(b"rs-webhook-key").decode()
    app = FastAPI()
    app.include_router(webhooks_router)
    app.state.settings = Settings(
        _env_file=None,
        resend_webhook_secret=SecretStr(secret),
    )
    app.state.mongo_database = db
    app.state.communication_metrics = CommunicationMetrics()

    raw = json.dumps(
        {
            "type": "email.delivered",
            "created_at": datetime.now(tz=UTC).isoformat(),
            "data": {"email_id": "ref-rs-tx"},
        },
        separators=(",", ":"),
    ).encode()
    headers = _sign(secret, "evt_rs_tx_1", str(int(time.time())), raw)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as http:
        first = await http.post("/webhooks/resend", content=raw, headers=headers)
        second = await http.post("/webhooks/resend", content=raw, headers=headers)

    assert first.status_code == 200 and first.json() == {"status": "processed"}
    assert second.status_code == 200 and second.json() == {"status": "duplicate"}

    updated = await db["auth_otp_delivery_outbox"].find_one({"_id": outbox_id})
    assert updated is not None and updated["provider_status"] == "delivered"
    events = [
        e async for e in db[V11_WEBHOOK_COLLECTION].find({"event_id": "evt_rs_tx_1"})
    ]
    assert len(events) == 1
