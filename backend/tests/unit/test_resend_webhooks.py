import base64
import hashlib
import hmac
import json
import time
from collections.abc import AsyncIterator, Callable
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest
from bson import ObjectId
from fastapi import FastAPI
from pydantic import SecretStr
from pymongo.errors import DuplicateKeyError

from app.api.v1.router import router as api_v1_router
from app.api.v1.webhooks import router as webhooks_router
from app.core.config import AuthWorkerSettings, Settings
from app.db.repository import Database
from app.integrations.resend_webhooks import (
    InvalidWebhook,
    ProviderEventOutcome,
    parse_resend_event,
    verify_resend_signature,
)
from app.modules.auth.delivery_outbox import AuthOtpDeliveryOutboxRepository
from app.modules.communication.metrics import CommunicationMetrics
from app.modules.notifications.repository import NotificationRepository


def _signature(secret: str, event_id: str, timestamp: str, raw: bytes) -> str:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = event_id.encode("ascii") + b"." + timestamp.encode("ascii") + b"." + raw
    return (
        "v1,"
        + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    )


def _signed_headers(
    secret: str,
    raw: bytes,
    *,
    event_id: str = "msg_fixture",
    timestamp: str | None = None,
) -> dict[str, str]:
    ts = timestamp if timestamp is not None else str(int(time.time()))
    return {
        "svix-id": event_id,
        "svix-timestamp": ts,
        "svix-signature": _signature(secret, event_id, ts, raw),
        "content-type": "application/json",
    }


class _FakeUpdateResult:
    def __init__(self, modified_count: int) -> None:
        self.modified_count = modified_count


class _FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs
        self._limit: int | None = None

    def limit(self, count: int) -> "_FakeCursor":
        self._limit = count
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        cap = self._limit if self._limit is not None else length
        if cap is None:
            return [deepcopy(d) for d in self._docs]
        return [deepcopy(d) for d in self._docs[:cap]]


class _FakeCollection:
    def __init__(
        self,
        name: str,
        docs: list[dict[str, Any]] | None = None,
        *,
        fail_update_times: int = 0,
    ) -> None:
        self.name = name
        self.docs: list[dict[str, Any]] = docs if docs is not None else []
        self.fail_update_times = fail_update_times
        self.raise_duplicate_on_insert = False

    def _matches(self, doc: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, value in query.items():
            if key == "$or":
                assert isinstance(value, list)
                if not any(self._matches(doc, branch) for branch in value):
                    return False
                continue
            if isinstance(value, dict):
                if "$lt" in value:
                    current = doc.get(key)
                    if current is None or not (current < value["$lt"]):
                        return False
                if "$exists" in value:
                    exists = key in doc
                    if exists is not bool(value["$exists"]):
                        return False
                continue
            if doc.get(key) != value:
                return False
        return True

    def find(
        self,
        query: dict[str, Any],
        projection: dict[str, int] | None = None,
        session: Any = None,
    ) -> _FakeCursor:
        matched = [d for d in self.docs if self._matches(d, query)]
        if projection:
            projected = []
            for d in matched:
                row: dict[str, Any] = {}
                for k, include in projection.items():
                    if include and k in d:
                        row[k] = d[k]
                projected.append(row)
            return _FakeCursor(projected)
        return _FakeCursor(matched)

    async def find_one(
        self,
        query: dict[str, Any],
        projection: dict[str, int] | None = None,
        session: Any = None,
    ) -> dict[str, Any] | None:
        for doc in self.docs:
            if self._matches(doc, query):
                if projection:
                    return {
                        k: deepcopy(doc[k])
                        for k, v in projection.items()
                        if v and k in doc
                    }
                return deepcopy(doc)
        return None

    async def insert_one(self, doc: dict[str, Any], session: Any = None) -> None:
        if self.raise_duplicate_on_insert:
            raise DuplicateKeyError("duplicate event")
        if self.name == "provider_webhook_events":
            for existing in self.docs:
                if existing.get("provider") == doc.get("provider") and existing.get(
                    "event_id"
                ) == doc.get("event_id"):
                    raise DuplicateKeyError("duplicate event")
        stored = deepcopy(doc)
        stored.setdefault("_id", ObjectId())
        self.docs.append(stored)

    async def update_one(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        session: Any = None,
    ) -> _FakeUpdateResult:
        if self.fail_update_times > 0:
            self.fail_update_times -= 1
            raise RuntimeError("transient database error")
        for doc in self.docs:
            if self._matches(doc, query):
                for key, value in update.get("$set", {}).items():
                    doc[key] = deepcopy(value)
                return _FakeUpdateResult(1)
        return _FakeUpdateResult(0)


class _FakeSession:
    def __init__(self, db: "_FakeWebhookDatabase") -> None:
        self._db = db

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    async def with_transaction(self, callback: Callable[[Any], Any]) -> Any:
        snapshot = {
            name: deepcopy(col.docs) for name, col in self._db.collections.items()
        }
        try:
            return await callback(self)
        except Exception:
            for name, docs in snapshot.items():
                self._db.collections[name].docs = docs
            raise


class _FakeClient:
    def __init__(self, db: "_FakeWebhookDatabase") -> None:
        self._db = db

    def start_session(self) -> _FakeSession:
        return _FakeSession(self._db)


class _FakeWebhookDatabase:
    def __init__(self) -> None:
        self.collections: dict[str, _FakeCollection] = {
            "provider_webhook_events": _FakeCollection("provider_webhook_events"),
            "auth_otp_delivery_outbox": _FakeCollection("auth_otp_delivery_outbox"),
            "notification_outbox": _FakeCollection("notification_outbox"),
            "organization_invitation_outbox": _FakeCollection(
                "organization_invitation_outbox"
            ),
        }
        self.client = _FakeClient(self)

    def __getitem__(self, name: str) -> _FakeCollection:
        return self.collections[name]


def _make_webhook_app(
    secret: str,
    db: _FakeWebhookDatabase,
    *,
    max_body_bytes: int = 65536,
    tolerance_seconds: int = 300,
) -> FastAPI:
    app = FastAPI()
    app.include_router(webhooks_router)
    app.state.settings = Settings(
        _env_file=None,
        resend_webhook_secret=SecretStr(secret),
        resend_webhook_max_body_bytes=max_body_bytes,
        resend_webhook_timestamp_tolerance_seconds=tolerance_seconds,
    )
    app.state.mongo_database = db
    app.state.communication_metrics = CommunicationMetrics()
    return app


def _auth_outbox_doc(
    *,
    provider_reference: str,
    provider_status: str = "accepted",
    provider_event_rank: int = 10,
    provider_event_id: str | None = None,
    user_id: ObjectId | None = None,
) -> dict[str, Any]:
    now = datetime.now(tz=UTC)
    return {
        "_id": ObjectId(),
        "challenge_id": "c" * 32,
        "generation": 1,
        "user_id": user_id or ObjectId(),
        "channel": "email",
        "purpose": "login_email",
        "identity_digest": "a" * 64,
        "request_id": "req-1",
        "ip_hash": "b" * 64,
        "stage": "delivery",
        "status": "sent",
        "delivery_attempts": 1,
        "available_at": now,
        "expires_at": now + timedelta(minutes=10),
        "provider_reference": provider_reference,
        "provider_status": provider_status,
        "provider_event_id": provider_event_id,
        "provider_event_rank": provider_event_rank,
        "created_at": now,
        "updated_at": now,
    }


def _notification_outbox_doc(
    *,
    provider_reference: str,
    provider_status: str = "accepted",
    provider_event_rank: int = 10,
) -> dict[str, Any]:
    now = datetime.now(tz=UTC)
    return {
        "_id": ObjectId(),
        "notification_id": "n" * 32,
        "contact_change_id": "m" * 32,
        "user_id": ObjectId(),
        "channel": "email",
        "encrypted_recipient": "",
        "encrypted_message": "",
        "status": "sent",
        "attempts": 1,
        "available_at": now,
        "expires_at": now + timedelta(minutes=10),
        "created_at": now,
        "updated_at": now,
        "provider_reference": provider_reference,
        "provider_status": provider_status,
        "provider_event_rank": provider_event_rank,
    }


# --- Unit tests for verification and parsing primitives ---


def test_resend_signature_verification_accepts_raw_body_and_rejects_replay() -> None:
    secret = "whsec_" + base64.b64encode(b"fixture-signing-key").decode()
    event_id = "msg_fixture"
    timestamp = "1700000000"
    raw = json.dumps(
        {
            "type": "email.delivered",
            "created_at": "2023-11-14T22:13:20Z",
            "data": {"email_id": "56761188-7520-42d8-8898-ff6fc54ce618"},
        },
        separators=(",", ":"),
    ).encode()
    signature = _signature(secret, event_id, timestamp, raw)
    verify_resend_signature(
        raw_body=raw,
        secret=secret,
        svix_id=event_id,
        svix_timestamp=timestamp,
        svix_signature=signature,
        tolerance_seconds=300,
        now=1700000100,
    )
    with pytest.raises(InvalidWebhook):
        verify_resend_signature(
            raw_body=raw,
            secret=secret,
            svix_id=event_id,
            svix_timestamp=timestamp,
            svix_signature=signature,
            tolerance_seconds=300,
            now=1700000401,
        )


def test_resend_signature_rejects_modified_raw_body() -> None:
    secret = "whsec_" + base64.b64encode(b"fixture-signing-key").decode()
    raw = (
        b'{"type":"email.sent","created_at":"2026-01-01T00:00:00Z",'
        b'"data":{"email_id":"fixture"}}'
    )
    signature = _signature(secret, "msg_fixture", "1700000000", raw)
    with pytest.raises(InvalidWebhook):
        verify_resend_signature(
            raw_body=raw + b" ",
            secret=secret,
            svix_id="msg_fixture",
            svix_timestamp="1700000000",
            svix_signature=signature,
            now=1700000100,
        )


def test_resend_event_parser_rejects_duplicate_keys_and_malformed_references() -> None:
    malformed = (
        b'{"type":"email.sent","type":"email.delivered",'
        b'"created_at":"2026-01-01T00:00:00Z","data":{"email_id":"fixture"}}'
    )
    with pytest.raises(InvalidWebhook):
        parse_resend_event(malformed)
    with pytest.raises(InvalidWebhook):
        parse_resend_event(
            b'{"type":"email.delivered","created_at":"2026-01-01T00:00:00Z","data":{"email_id":"../../secret"}}'
        )
    with pytest.raises(InvalidWebhook):
        parse_resend_event(
            b'{"type":"email.delivered","created_at":"2026-01-01T00:00:00","data":{"email_id":"fixture"}}'
        )
    with pytest.raises(InvalidWebhook):
        parse_resend_event(
            b'{"type":"email.unknown","created_at":"2026-01-01T00:00:00Z","data":{"email_id":"fixture"}}'
        )


# --- FastAPI endpoint security tests ---


@pytest.mark.asyncio
async def test_endpoint_raw_body_signature_and_timestamp_replay() -> None:
    secret = "whsec_" + base64.b64encode(b"endpoint-signing-key").decode()
    db = _FakeWebhookDatabase()
    db["auth_otp_delivery_outbox"].docs.append(
        _auth_outbox_doc(provider_reference="ref-1")
    )
    app = _make_webhook_app(secret, db)
    raw = (
        b'{"type":"email.delivered","created_at":"2026-01-01T00:00:00Z",'
        b'"data":{"email_id":"ref-1"}}'
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        # Modified body fails signature check with 401
        bad_headers = _signed_headers(secret, raw, event_id="evt_bad_sig")
        bad = await client.post(
            "/webhooks/resend", content=raw + b" ", headers=bad_headers
        )
        assert bad.status_code == 401

        # Stale timestamp fails replay check with 401
        stale_ts = str(int(time.time()) - 3600)
        stale_headers = _signed_headers(
            secret, raw, event_id="evt_stale_ts", timestamp=stale_ts
        )
        stale = await client.post(
            "/webhooks/resend", content=raw, headers=stale_headers
        )
        assert stale.status_code == 401

        # Valid signed request succeeds
        ok_headers = _signed_headers(secret, raw, event_id="evt_ok")
        ok = await client.post("/webhooks/resend", content=raw, headers=ok_headers)
        assert ok.status_code == 200
        assert ok.json() == {"status": "processed"}

    snapshot = app.state.communication_metrics.snapshot()
    assert snapshot["rejected_signature"] == 2
    assert snapshot["delivery"] == 1


@pytest.mark.asyncio
async def test_endpoint_rejects_oversized_bodies(
    # Covers declared Content-Length, chunked stream, and misleading Content-Length
) -> None:
    secret = "whsec_" + base64.b64encode(b"endpoint-signing-key").decode()
    db = _FakeWebhookDatabase()
    app = _make_webhook_app(secret, db, max_body_bytes=1024)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        # Declared Content-Length > max_bytes
        resp_cl = await client.post(
            "/webhooks/resend",
            content=b"{}",
            headers={"content-length": "2048"},
        )
        assert resp_cl.status_code == 413

        # Streaming body without Content-Length exceeding max_bytes
        async def _oversized_stream() -> AsyncIterator[bytes]:
            yield b"a" * 600
            yield b"b" * 600

        resp_stream = await client.post(
            "/webhooks/resend",
            content=_oversized_stream(),
        )
        assert resp_stream.status_code == 413

        # Misleadingly small Content-Length header with oversized body
        resp_misleading = await client.post(
            "/webhooks/resend",
            content=b"x" * 1500,
            headers={"content-length": "10"},
        )
        assert resp_misleading.status_code == 413


@pytest.mark.asyncio
async def test_endpoint_rejects_malformed_json_with_400() -> None:
    secret = "whsec_" + base64.b64encode(b"endpoint-signing-key").decode()
    db = _FakeWebhookDatabase()
    app = _make_webhook_app(secret, db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        for idx, bad_body in enumerate(
            [
                b"{not-json",
                b'{"type":"email.sent","type":"email.delivered","created_at":"2026-01-01T00:00:00Z","data":{"email_id":"ref-1"}}',
                b'{"type":"email.delivered","created_at":"2026-01-01T00:00:00","data":{"email_id":"ref-1"}}',
            ]
        ):
            headers = _signed_headers(secret, bad_body, event_id=f"evt_malformed_{idx}")
            resp = await client.post(
                "/webhooks/resend", content=bad_body, headers=headers
            )
            assert resp.status_code == 400

    assert app.state.communication_metrics.snapshot()["malformed"] == 3


@pytest.mark.asyncio
async def test_endpoint_duplicate_svix_id_and_raw_body_redaction() -> None:
    secret = "whsec_" + base64.b64encode(b"endpoint-signing-key").decode()
    db = _FakeWebhookDatabase()
    db["auth_otp_delivery_outbox"].docs.append(
        _auth_outbox_doc(provider_reference="ref-redact")
    )
    app = _make_webhook_app(secret, db)
    raw = json.dumps(
        {
            "type": "email.delivered",
            "created_at": "2026-01-01T00:00:00Z",
            "data": {
                "email_id": "ref-redact",
                "to": ["victim@example.org"],
                "subject": "Your OTP is 654321",
                "html": "<p>Sensitive body</p>",
            },
        },
        separators=(",", ":"),
    ).encode()
    headers = _signed_headers(secret, raw, event_id="evt_dup_1")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        first = await client.post("/webhooks/resend", content=raw, headers=headers)
        second = await client.post("/webhooks/resend", content=raw, headers=headers)

    assert first.status_code == 200 and first.json() == {"status": "processed"}
    assert second.status_code == 200 and second.json() == {"status": "duplicate"}
    assert len(db["provider_webhook_events"].docs) == 1
    stored = db["provider_webhook_events"].docs[0]
    assert set(stored.keys()) == {
        "_id",
        "provider",
        "event_id",
        "event_type",
        "provider_reference",
        "payload_digest",
        "event_at",
        "received_at",
    }
    assert stored["payload_digest"] == hashlib.sha256(raw).hexdigest()
    assert "victim@example.org" not in json.dumps(stored, default=str)
    assert "654321" not in json.dumps(stored, default=str)
    assert "Sensitive body" not in json.dumps(stored, default=str)


@pytest.mark.asyncio
async def test_endpoint_unknown_same_rank_stale_and_retention() -> None:
    secret = "whsec_" + base64.b64encode(b"endpoint-signing-key").decode()
    db = _FakeWebhookDatabase()
    outbox_doc = _auth_outbox_doc(
        provider_reference="ref-mono",
        provider_status="accepted",
        provider_event_rank=10,
    )
    db["auth_otp_delivery_outbox"].docs.append(outbox_doc)
    app = _make_webhook_app(secret, db)

    async def _send(event_type: str, email_id: str, event_id: str) -> httpx.Response:
        raw = json.dumps(
            {
                "type": event_type,
                "created_at": "2026-01-01T00:00:00Z",
                "data": {"email_id": email_id},
            },
            separators=(",", ":"),
        ).encode()
        headers = _signed_headers(secret, raw, event_id=event_id)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.post("/webhooks/resend", content=raw, headers=headers)

    # 1. Unknown reference
    r_unknown = await _send("email.delivered", "ref-missing", "evt_u1")
    assert r_unknown.status_code == 200
    assert r_unknown.json() == {"status": "processed"}

    # 2. Same-rank already-accepted email.sent -> already_processed
    r_same_rank = await _send("email.sent", "ref-mono", "evt_s1")
    assert r_same_rank.status_code == 200

    # 3. Delivered advances rank 10 -> 30
    r_delivered = await _send("email.delivered", "ref-mono", "evt_d1")
    assert r_delivered.status_code == 200
    assert db["auth_otp_delivery_outbox"].docs[0]["provider_status"] == "delivered"

    # 4. Out-of-order delayed (rank 20) after delivered (rank 30) -> stale
    r_delayed = await _send("email.delivery_delayed", "ref-mono", "evt_del1")
    assert r_delayed.status_code == 200
    assert db["auth_otp_delivery_outbox"].docs[0]["provider_status"] == "delivered"

    # 5. Bounce (rank 40) advances delivered -> bounced
    r_bounced = await _send("email.bounced", "ref-mono", "evt_b1")
    assert r_bounced.status_code == 200
    assert db["auth_otp_delivery_outbox"].docs[0]["provider_status"] == "bounced"

    # 6. Subsequent complaint (rank 40) preserves bounced & retains complaint event
    r_complained = await _send("email.complained", "ref-mono", "evt_c1")
    assert r_complained.status_code == 200
    assert db["auth_otp_delivery_outbox"].docs[0]["provider_status"] == "bounced"

    event_types = [e["event_type"] for e in db["provider_webhook_events"].docs]
    assert "email.bounced" in event_types
    assert "email.complained" in event_types

    # 7. Delivery failures never trigger OTP resend or alter delivery_attempts/status
    stored_outbox = db["auth_otp_delivery_outbox"].docs[0]
    assert stored_outbox["status"] == "sent"
    assert stored_outbox["delivery_attempts"] == 1
    assert len(db["auth_otp_delivery_outbox"].docs) == 1

    metrics = app.state.communication_metrics.snapshot()
    assert metrics["unknown_reference"] == 1
    assert metrics["already_processed"] == 1
    assert metrics["delivery"] == 1
    assert metrics["stale"] == 2
    assert metrics["bounce"] == 1
    assert metrics["complaint"] == 1


@pytest.mark.asyncio
async def test_endpoint_and_repositories_fail_closed_on_ambiguous_references() -> None:
    secret = "whsec_" + base64.b64encode(b"endpoint-signing-key").decode()
    db = _FakeWebhookDatabase()
    # Two tenants/users sharing a synthetic provider_reference in auth outbox
    db["auth_otp_delivery_outbox"].docs.append(
        _auth_outbox_doc(provider_reference="ref-dup", user_id=ObjectId())
    )
    db["auth_otp_delivery_outbox"].docs.append(
        _auth_outbox_doc(provider_reference="ref-dup", user_id=ObjectId())
    )
    # Cross-outbox collision
    db["auth_otp_delivery_outbox"].docs.append(
        _auth_outbox_doc(provider_reference="ref-cross", user_id=ObjectId())
    )
    db["notification_outbox"].docs.append(
        _notification_outbox_doc(provider_reference="ref-cross")
    )
    app = _make_webhook_app(secret, db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        for idx, ref in enumerate(("ref-dup", "ref-cross")):
            raw = json.dumps(
                {
                    "type": "email.delivered",
                    "created_at": "2026-01-01T00:00:00Z",
                    "data": {"email_id": ref},
                },
                separators=(",", ":"),
            ).encode()
            resp = await client.post(
                "/webhooks/resend",
                content=raw,
                headers=_signed_headers(secret, raw, event_id=f"evt_amb_{idx}"),
            )
            assert resp.status_code == 200
            assert resp.json() == {"status": "ambiguous"}

    # Neither outbox record was modified
    for doc in db["auth_otp_delivery_outbox"].docs:
        assert doc["provider_status"] == "accepted"
    assert db["notification_outbox"].docs[0]["provider_status"] == "accepted"
    assert app.state.communication_metrics.snapshot()["ambiguous_reference"] == 2

    # Direct repository calls also fail closed
    repo_outcome = await AuthOtpDeliveryOutboxRepository(
        cast(Database, db)
    ).apply_provider_event(
        provider_reference="ref-dup",
        provider_status="delivered",
        event_id="evt_direct",
        event_at=datetime.now(tz=UTC),
        event_rank=30,
    )
    assert repo_outcome is ProviderEventOutcome.AMBIGUOUS_REFERENCE

    db["notification_outbox"].docs.append(
        _notification_outbox_doc(provider_reference="ref-cross")
    )
    notif_outcome = await NotificationRepository(
        cast(Database, db)
    ).apply_provider_event(
        provider_reference="ref-cross",
        provider_status="delivered",
        event_id="evt_direct_n",
        event_at=datetime.now(tz=UTC),
        event_rank=30,
    )
    assert notif_outcome is ProviderEventOutcome.AMBIGUOUS_REFERENCE


@pytest.mark.asyncio
async def test_endpoint_transaction_rollback_allows_retry() -> None:
    secret = "whsec_" + base64.b64encode(b"endpoint-signing-key").decode()
    db = _FakeWebhookDatabase()
    db["auth_otp_delivery_outbox"].docs.append(
        _auth_outbox_doc(provider_reference="ref-retry")
    )
    db["auth_otp_delivery_outbox"].fail_update_times = 1
    app = _make_webhook_app(secret, db)
    raw = (
        b'{"type":"email.delivered","created_at":"2026-01-01T00:00:00Z",'
        b'"data":{"email_id":"ref-retry"}}'
    )
    headers = _signed_headers(secret, raw, event_id="evt_retry_1")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        failed = await client.post("/webhooks/resend", content=raw, headers=headers)
        assert failed.status_code == 500
        # Failed processing must NOT leave a dedup record behind
        assert db["provider_webhook_events"].docs == []

        retried = await client.post("/webhooks/resend", content=raw, headers=headers)
        assert retried.status_code == 200
        assert retried.json() == {"status": "processed"}
        assert db["auth_otp_delivery_outbox"].docs[0]["provider_status"] == "delivered"
        assert len(db["provider_webhook_events"].docs) == 1


def test_twofactor_live_status_integration_remains_disabled() -> None:
    settings = Settings(_env_file=None)
    worker_settings = AuthWorkerSettings(_env_file=None)
    assert worker_settings.twofactor_live_enabled is False
    assert settings.auth_sms_provider == "disabled"
    test_app = FastAPI()
    test_app.include_router(api_v1_router)
    route_paths = set(test_app.openapi()["paths"].keys())
    assert "/webhooks/resend" in route_paths
    assert not any("twofactor" in path.lower() for path in route_paths)
