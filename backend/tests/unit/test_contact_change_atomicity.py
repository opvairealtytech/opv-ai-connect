"""Simulated in-memory transaction & recovery regression tests for contact changes.

NOTE: These tests use an in-memory transactional simulator because no local
MongoDB replica set binary (`mongod`) is installed in this environment. They
do NOT replace live MongoDB replica-set transaction verification.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure

from app.db.base import utc_now
from app.db.initialization import COLLECTION_VALIDATORS
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.models import (
    ActiveOtpChallengeDocument,
    AuthSessionDocument,
    ContactChangeDocument,
    ContactChangePurpose,
    ContactChangeStage,
    OtpChannel,
    OtpPurpose,
)
from app.modules.auth.service import AuthPrincipal
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from tests.unit.test_auth_runtime import build_auth_service


class InMemoryCollection:
    def __init__(
        self,
        store: dict[str, list[dict[str, Any]]],
        name: str,
        *,
        unique_fields: tuple[str, ...] = (),
        on_insert: Callable[[str, dict[str, Any]], None] | None = None,
        on_update: Callable[[str, dict[str, Any]], None] | None = None,
        session_log: list[tuple[str, str, object | None]] | None = None,
    ) -> None:
        self._store = store
        self._name = name
        self._unique_fields = unique_fields
        self._on_insert = on_insert
        self._on_update = on_update
        self._session_log = session_log
        self._store.setdefault(name, [])

    @staticmethod
    def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, expected in query.items():
            actual = doc.get(key)
            if isinstance(expected, dict):
                for op, val in expected.items():
                    if op == "$ne" and actual == val:
                        return False
            elif actual != expected:
                return False
        return True

    def _record_session(self, op: str, session: object | None) -> None:
        if self._session_log is not None:
            self._session_log.append((self._name, op, session))

    async def insert_one(
        self,
        document: dict[str, Any],
        *,
        session: object | None = None,
    ) -> SimpleNamespace:
        self._record_session("insert_one", session)
        if self._on_insert is not None:
            self._on_insert(self._name, document)
        docs = self._store[self._name]
        for field in self._unique_fields:
            if any(d.get(field) == document.get(field) for d in docs):
                raise DuplicateKeyError(f"duplicate key on {field}")
        stored = deepcopy(document)
        stored.setdefault("_id", ObjectId())
        docs.append(stored)
        return SimpleNamespace(inserted_id=stored["_id"])

    async def find_one(
        self,
        query: dict[str, Any],
        projection: dict[str, Any] | None = None,
        *,
        session: object | None = None,
    ) -> dict[str, Any] | None:
        del projection
        self._record_session("find_one", session)
        for doc in self._store[self._name]:
            if self._matches(doc, query):
                return deepcopy(doc)
        return None

    async def find_one_and_update(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        *,
        return_document: bool = ReturnDocument.AFTER,
        session: object | None = None,
    ) -> dict[str, Any] | None:
        self._record_session("find_one_and_update", session)
        for doc in self._store[self._name]:
            if self._matches(doc, query):
                if self._on_update is not None:
                    self._on_update(self._name, doc)
                before = deepcopy(doc)
                if "$set" in update:
                    doc.update(deepcopy(update["$set"]))
                return (
                    deepcopy(doc) if return_document == ReturnDocument.AFTER else before
                )
        return None

    async def update_many(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        *,
        session: object | None = None,
    ) -> SimpleNamespace:
        self._record_session("update_many", session)
        modified = 0
        for doc in self._store[self._name]:
            if self._matches(doc, query):
                if self._on_update is not None:
                    self._on_update(self._name, doc)
                if "$set" in update:
                    doc.update(deepcopy(update["$set"]))
                modified += 1
        return SimpleNamespace(modified_count=modified)


class TransactionalSession:
    def __init__(
        self,
        store: dict[str, list[dict[str, Any]]],
        *,
        error: Exception | None = None,
    ) -> None:
        self._store = store
        self._error = error

    async def __aenter__(self) -> TransactionalSession:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def with_transaction(
        self,
        callback: Callable[[Any], Awaitable[Any]],
    ) -> Any:
        if self._error is not None:
            raise self._error
        snapshot = deepcopy(self._store)
        try:
            return await callback(self)
        except Exception:
            self._store.clear()
            self._store.update(snapshot)
            raise


class TransactionalClient:
    def __init__(
        self,
        store: dict[str, list[dict[str, Any]]],
        *,
        transaction_error: Exception | None = None,
    ) -> None:
        self._store = store
        self._transaction_error = transaction_error
        self.sessions: list[TransactionalSession] = []

    def start_session(self) -> TransactionalSession:
        session = TransactionalSession(self._store, error=self._transaction_error)
        self.sessions.append(session)
        return session


class InMemoryDatabase:
    def __init__(
        self,
        *,
        transactional: bool = True,
        transaction_error: Exception | None = None,
        on_insert: Callable[[str, dict[str, Any]], None] | None = None,
        on_update: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self.session_log: list[tuple[str, str, object | None]] = []
        self.store: dict[str, list[dict[str, Any]]] = {
            "users": [],
            "auth_sessions": [],
            "auth_contact_change_challenges": [],
            "notification_outbox": [],
            "auth_audit_events": [],
        }
        self._collections: dict[str, InMemoryCollection] = {
            "users": InMemoryCollection(
                self.store,
                "users",
                unique_fields=("normalized_email",),
                on_insert=on_insert,
                on_update=on_update,
                session_log=self.session_log,
            ),
            "auth_sessions": InMemoryCollection(
                self.store,
                "auth_sessions",
                on_insert=on_insert,
                on_update=on_update,
                session_log=self.session_log,
            ),
            "auth_contact_change_challenges": InMemoryCollection(
                self.store,
                "auth_contact_change_challenges",
                unique_fields=("challenge_id",),
                on_insert=on_insert,
                on_update=on_update,
                session_log=self.session_log,
            ),
            "notification_outbox": InMemoryCollection(
                self.store,
                "notification_outbox",
                unique_fields=("notification_id",),
                on_insert=on_insert,
                on_update=on_update,
                session_log=self.session_log,
            ),
            "auth_audit_events": InMemoryCollection(
                self.store,
                "auth_audit_events",
                on_insert=on_insert,
                on_update=on_update,
                session_log=self.session_log,
            ),
        }
        self.client: TransactionalClient | None = (
            TransactionalClient(self.store, transaction_error=transaction_error)
            if transactional
            else None
        )

    def __getitem__(self, name: str) -> InMemoryCollection:
        if name not in self._collections:
            self._collections[name] = InMemoryCollection(
                self.store, name, session_log=self.session_log
            )
        return self._collections[name]


def _seed_contact_change(
    database: InMemoryDatabase,
    *,
    purpose: ContactChangePurpose = ContactChangePurpose.EMAIL,
    old_email: str = "casey@example.org",
    new_email: str = "new@example.org",
    old_phone: str = "+447911123456",
    new_phone: str = "+447911123457",
    mark_both_verified_and_completed: bool = False,
) -> tuple[
    UserDocument,
    AuthPrincipal,
    str,
    str,
    ContactChangeDocument,
    ActiveOtpChallengeDocument,
    Any,
]:
    service = build_auth_service(cast(Any, database))
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email=old_email,
        normalized_email=old_email,
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number=old_phone,
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    database.store["users"].append(user.to_bson())
    session = AuthSessionDocument(
        id=ObjectId(),
        user_id=user.id,
        refresh_generation=0,
        refresh_token_digest="a" * 64,
        identity_digest="b" * 64,
        created_at=now,
        expires_at=now + timedelta(days=1),
        last_used_at=now,
    )
    database.store["auth_sessions"].append(session.to_bson())
    operation_id = "o" * 32
    existing_challenge_id = "x" * 32
    challenge_id = "c" * 32
    old_identity = old_email if purpose is ContactChangePurpose.EMAIL else old_phone
    target = new_email if purpose is ContactChangePurpose.EMAIL else new_phone
    channel = "email" if purpose is ContactChangePurpose.EMAIL else "phone"
    otp_purpose = (
        OtpPurpose.CONTACT_NEW_EMAIL
        if purpose is ContactChangePurpose.EMAIL
        else OtpPurpose.CONTACT_NEW_MOBILE
    )
    current_hash = service._identity_digest(old_identity)
    target_hash = service._identity_digest(target)
    encrypted_target = service._delivery_cipher.encrypt(
        kind="identity",
        challenge_id=challenge_id,
        channel=channel,
        purpose=otp_purpose.value,
        value=target,
    )
    existing_record = ContactChangeDocument(
        challenge_id=existing_challenge_id,
        user_id=user.id,
        purpose=purpose,
        operation_id=operation_id,
        stage=ContactChangeStage.EXISTING,
        current_identity_hash=current_hash,
        target_identity_hash=target_hash,
        target_identity_encrypted=None,
        otp_digest="e" * 64,
        expires_at=now + timedelta(minutes=5),
        consumed_at=now if mark_both_verified_and_completed else None,
        completed_at=now if mark_both_verified_and_completed else None,
    )
    record = ContactChangeDocument(
        challenge_id=challenge_id,
        user_id=user.id,
        purpose=purpose,
        operation_id=operation_id,
        stage=ContactChangeStage.NEW,
        current_identity_hash=current_hash,
        target_identity_hash=target_hash,
        target_identity_encrypted=encrypted_target,
        otp_digest="d" * 64,
        expires_at=now + timedelta(minutes=5),
        consumed_at=now if mark_both_verified_and_completed else None,
        completed_at=now if mark_both_verified_and_completed else None,
    )
    database.store["auth_contact_change_challenges"].append(existing_record.to_bson())
    database.store["auth_contact_change_challenges"].append(record.to_bson())
    challenge = ActiveOtpChallengeDocument(
        id=ObjectId(),
        identity_digest=target_hash,
        channel=OtpChannel.EMAIL
        if purpose is ContactChangePurpose.EMAIL
        else OtpChannel.PHONE,
        purpose=otp_purpose,
        generation=1,
        challenge_id=challenge_id,
        user_id=user.id,
        otp_digest="d" * 64,
        expires_at=now + timedelta(minutes=5),
        contact_change_id=operation_id,
        contact_stage=ContactChangeStage.NEW.value,
    )
    return (
        user,
        AuthPrincipal(user=user, session=session),
        operation_id,
        challenge_id,
        record,
        challenge,
        service,
    )


def _wire_verification(
    monkeypatch: pytest.MonkeyPatch,
    service: Any,
    challenge: ActiveOtpChallengeDocument,
    record: ContactChangeDocument,
) -> None:
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._active_challenges,
        "consume",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._contact_changes,
        "existing_verified",
        AsyncMock(return_value=True),
    )
    monkeypatch.setattr(
        service._contact_changes,
        "consume",
        AsyncMock(return_value=record),
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())


def test_v6_contact_change_validator_includes_completed_at_and_constraints() -> None:
    validator = COLLECTION_VALIDATORS["auth_contact_change_challenges"]["$jsonSchema"]
    assert isinstance(validator, dict)
    required = validator["required"]
    assert isinstance(required, list)
    assert "completed_at" in required
    props = validator["properties"]
    assert isinstance(props, dict)
    assert props["completed_at"] == {"bsonType": ["date", "null"]}
    assert props["challenge_id"]["minLength"] == 32
    assert props["challenge_id"]["maxLength"] == 64
    for digest_field in (
        "current_identity_hash",
        "target_identity_hash",
        "otp_digest",
    ):
        assert props[digest_field]["pattern"] == "^[a-fA-F0-9]{64}$"


@pytest.mark.asyncio
async def test_all_security_critical_operations_share_same_transaction_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = InMemoryDatabase(transactional=True)
    user, principal, op_id, ch_id, record, challenge, service = _seed_contact_change(
        database, purpose=ContactChangePurpose.EMAIL
    )
    _wire_verification(monkeypatch, service, challenge, record)

    await service.verify_contact_change(
        principal=principal,
        operation_id=op_id,
        challenge_id=ch_id,
        code="123456",
        purpose=ContactChangePurpose.EMAIL,
        stage=ContactChangeStage.NEW,
        client_ip="127.0.0.1",
        request_id="req-txn-all-ops",
    )

    assert database.client is not None
    assert len(database.client.sessions) == 1
    txn_session = database.client.sessions[0]
    expected_entries = {
        ("users", "find_one_and_update"),
        ("auth_sessions", "update_many"),
        ("auth_contact_change_challenges", "update_many"),
        ("notification_outbox", "insert_one"),
        ("auth_audit_events", "find_one"),
        ("auth_audit_events", "insert_one"),
    }
    observed_entries = {(col, op) for col, op, _ in database.session_log}
    assert expected_entries.issubset(observed_entries)
    assert all(sess is txn_session for _, _, sess in database.session_log)
    assert (
        sum(
            1
            for col, op, _ in database.session_log
            if col == "notification_outbox" and op == "insert_one"
        )
        == 2
    )
    assert database.store["users"][0]["normalized_email"] == "new@example.org"
    assert database.store["auth_sessions"][0]["revoked_reason"] == "contact_changed"
    assert all(
        doc["completed_at"] is not None
        for doc in database.store["auth_contact_change_challenges"]
    )
    ids = {doc["notification_id"] for doc in database.store["notification_outbox"]}
    assert ids == {
        service._contact_change_notification_id(
            operation_id=op_id, user_id=user.id, role="old"
        ),
        service._contact_change_notification_id(
            operation_id=op_id, user_id=user.id, role="new"
        ),
    }
    assert len(database.store["auth_audit_events"]) == 1
    assert (
        database.store["auth_audit_events"][0]["event_type"]
        == AuthAuditEventType.CONTACT_CHANGE_SUCCEEDED.value
    )


@pytest.mark.asyncio
async def test_transaction_rolls_back_on_partial_notification_enqueue_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notification_inserts = 0

    def fail_second_notification(collection: str, _doc: dict[str, Any]) -> None:
        nonlocal notification_inserts
        if collection == "notification_outbox":
            notification_inserts += 1
            if notification_inserts == 2:
                raise RuntimeError("simulated crash during second enqueue")

    database = InMemoryDatabase(transactional=True, on_insert=fail_second_notification)
    _user, principal, op_id, ch_id, record, challenge, service = _seed_contact_change(
        database, purpose=ContactChangePurpose.EMAIL
    )
    _wire_verification(monkeypatch, service, challenge, record)

    with pytest.raises(RuntimeError, match="simulated crash during second enqueue"):
        await service.verify_contact_change(
            principal=principal,
            operation_id=op_id,
            challenge_id=ch_id,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.NEW,
            client_ip="127.0.0.1",
            request_id="req-txn-rollback",
        )

    assert database.store["users"][0]["normalized_email"] == "casey@example.org"
    assert database.store["auth_sessions"][0]["revoked_at"] is None
    assert all(
        doc.get("completed_at") is None
        for doc in database.store["auth_contact_change_challenges"]
    )
    assert database.store["notification_outbox"] == []
    assert database.store["auth_audit_events"] == []


@pytest.mark.asyncio
async def test_transaction_rolls_back_on_audit_append_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_audit(collection: str, _doc: dict[str, Any]) -> None:
        if collection == "auth_audit_events":
            raise RuntimeError("simulated audit write failure")

    database = InMemoryDatabase(transactional=True, on_insert=fail_audit)
    _user, principal, op_id, ch_id, record, challenge, service = _seed_contact_change(
        database, purpose=ContactChangePurpose.MOBILE
    )
    _wire_verification(monkeypatch, service, challenge, record)

    with pytest.raises(RuntimeError, match="simulated audit write failure"):
        await service.verify_contact_change(
            principal=principal,
            operation_id=op_id,
            challenge_id=ch_id,
            code="123456",
            purpose=ContactChangePurpose.MOBILE,
            stage=ContactChangeStage.NEW,
            client_ip="127.0.0.1",
            request_id="req-txn-audit-fail",
        )

    assert database.store["users"][0]["phone_number"] == "+447911123456"
    assert database.store["auth_sessions"][0]["revoked_at"] is None
    assert database.store["notification_outbox"] == []
    assert database.store["auth_audit_events"] == []


@pytest.mark.asyncio
async def test_failed_contact_replacement_emits_no_success_notification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = InMemoryDatabase(transactional=True)
    _user, principal, op_id, ch_id, record, challenge, service = _seed_contact_change(
        database, purpose=ContactChangePurpose.EMAIL
    )
    database.store["users"][0]["normalized_email"] = "concurrent@example.org"
    _wire_verification(monkeypatch, service, challenge, record)

    with pytest.raises(HTTPException) as exc:
        await service.verify_contact_change(
            principal=principal,
            operation_id=op_id,
            challenge_id=ch_id,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.NEW,
            client_ip="127.0.0.1",
            request_id="req-replace-fail",
        )

    assert exc.value.status_code == 409
    assert database.store["auth_sessions"][0]["revoked_at"] is None
    assert all(
        doc.get("completed_at") is None
        for doc in database.store["auth_contact_change_challenges"]
    )
    assert database.store["notification_outbox"] == []
    assert [e["event_type"] for e in database.store["auth_audit_events"]] == [
        AuthAuditEventType.CONTACT_CHANGE_FAILED.value
    ]


@pytest.mark.asyncio
async def test_missing_transaction_support_fails_safely_with_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = InMemoryDatabase(transactional=False)
    _user, principal, op_id, ch_id, record, challenge, service = _seed_contact_change(
        database, purpose=ContactChangePurpose.EMAIL
    )
    _wire_verification(monkeypatch, service, challenge, record)

    with pytest.raises(HTTPException) as exc:
        await service.verify_contact_change(
            principal=principal,
            operation_id=op_id,
            challenge_id=ch_id,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.NEW,
            client_ip="127.0.0.1",
            request_id="req-no-txn",
        )

    assert exc.value.status_code == 503
    assert database.store["users"][0]["normalized_email"] == "casey@example.org"
    assert database.store["auth_sessions"][0]["revoked_at"] is None
    assert database.store["notification_outbox"] == []
    assert len(database.store["auth_audit_events"]) == 1
    assert (
        database.store["auth_audit_events"][0]["reason_code"]
        == "contact_change_transaction_unavailable"
    )


@pytest.mark.asyncio
async def test_standalone_mongodb_error_20_fails_safely_with_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = InMemoryDatabase(
        transactional=True,
        transaction_error=OperationFailure(
            "Transaction numbers are only allowed on a replica set member",
            code=20,
        ),
    )
    _user, principal, op_id, ch_id, record, challenge, service = _seed_contact_change(
        database, purpose=ContactChangePurpose.EMAIL
    )
    _wire_verification(monkeypatch, service, challenge, record)

    with pytest.raises(HTTPException) as exc:
        await service.verify_contact_change(
            principal=principal,
            operation_id=op_id,
            challenge_id=ch_id,
            code="123456",
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.NEW,
            client_ip="127.0.0.1",
            request_id="req-standalone-503",
        )

    assert exc.value.status_code == 503
    assert database.store["users"][0]["normalized_email"] == "casey@example.org"
    assert database.store["auth_sessions"][0]["revoked_at"] is None
    assert database.store["notification_outbox"] == []
    assert len(database.store["auth_audit_events"]) == 1
    assert (
        database.store["auth_audit_events"][0]["reason_code"]
        == "contact_change_transaction_unavailable"
    )


@pytest.mark.asyncio
async def test_recover_rejects_matching_contact_without_completed_op() -> None:
    database = InMemoryDatabase(transactional=True)
    user, _principal, op_id, _ch_id, _record, _challenge, service = (
        _seed_contact_change(
            database,
            purpose=ContactChangePurpose.EMAIL,
            mark_both_verified_and_completed=False,
        )
    )
    # Contact matches target, but operation is neither verified nor completed.
    database.store["users"][0]["email"] = "new@example.org"
    database.store["users"][0]["normalized_email"] = "new@example.org"

    result = await service.recover_contact_change(
        user_id=user.id,
        operation_id=op_id,
        purpose=ContactChangePurpose.EMAIL,
        old_identity="casey@example.org",
        target_identity="new@example.org",
        request_id="req-uncompleted-op",
        client_ip="127.0.0.1",
    )

    assert result["recovered"] is False
    assert result["reason"] == "operation_not_verified"
    assert database.store["notification_outbox"] == []
    assert database.store["auth_audit_events"] == []


@pytest.mark.asyncio
async def test_recover_contact_change_rejects_verified_but_uncompleted_operation() -> (
    None
):
    database = InMemoryDatabase(transactional=True)
    user, _principal, op_id, _ch_id, _record, _challenge, service = (
        _seed_contact_change(
            database,
            purpose=ContactChangePurpose.EMAIL,
            mark_both_verified_and_completed=True,
        )
    )
    for doc in database.store["auth_contact_change_challenges"]:
        doc["completed_at"] = None
    database.store["users"][0]["email"] = "new@example.org"
    database.store["users"][0]["normalized_email"] = "new@example.org"

    result = await service.recover_contact_change(
        user_id=user.id,
        operation_id=op_id,
        purpose=ContactChangePurpose.EMAIL,
        old_identity="casey@example.org",
        target_identity="new@example.org",
        request_id="req-no-completed-at",
        client_ip="127.0.0.1",
    )

    assert result["recovered"] is False
    assert result["reason"] == "operation_not_completed"
    assert database.store["notification_outbox"] == []
    assert database.store["auth_audit_events"] == []


@pytest.mark.asyncio
async def test_recover_contact_change_rejects_mismatched_identity_hash() -> None:
    database = InMemoryDatabase(transactional=True)
    user, _principal, op_id, _ch_id, _record, _challenge, service = (
        _seed_contact_change(
            database,
            purpose=ContactChangePurpose.EMAIL,
            mark_both_verified_and_completed=True,
        )
    )
    database.store["users"][0]["email"] = "other@example.org"
    database.store["users"][0]["normalized_email"] = "other@example.org"

    result = await service.recover_contact_change(
        user_id=user.id,
        operation_id=op_id,
        purpose=ContactChangePurpose.EMAIL,
        old_identity="casey@example.org",
        target_identity="other@example.org",
        request_id="req-hash-mismatch",
        client_ip="127.0.0.1",
    )

    assert result["recovered"] is False
    assert result["reason"] == "operation_identity_mismatch"
    assert database.store["notification_outbox"] == []
    assert database.store["auth_audit_events"] == []


@pytest.mark.asyncio
async def test_recover_contact_change_rejects_unauthorized_actor_principal() -> None:
    database = InMemoryDatabase(transactional=True)
    user, principal, op_id, _ch_id, _record, _challenge, service = _seed_contact_change(
        database,
        purpose=ContactChangePurpose.EMAIL,
        mark_both_verified_and_completed=True,
    )
    wrong_actor = AuthPrincipal(
        user=principal.user.model_copy(update={"id": ObjectId()}),
        session=principal.session,
        scope="full",
    )
    with pytest.raises(HTTPException) as exc:
        await service.recover_contact_change(
            user_id=user.id,
            operation_id=op_id,
            purpose=ContactChangePurpose.EMAIL,
            old_identity="casey@example.org",
            target_identity="new@example.org",
            request_id="req-cross-user",
            actor_principal=wrong_actor,
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_recover_repairs_bound_completed_operation_idempotently() -> None:
    database = InMemoryDatabase(transactional=True)
    user, principal, op_id, _ch_id, _record, _challenge, service = _seed_contact_change(
        database,
        purpose=ContactChangePurpose.EMAIL,
        mark_both_verified_and_completed=True,
    )
    database.store["users"][0]["email"] = "new@example.org"
    database.store["users"][0]["normalized_email"] = "new@example.org"
    # Seed only the "old" notification intent to simulate a partial state.
    old_id = service._contact_change_notification_id(
        operation_id=op_id, user_id=user.id, role="old"
    )
    await service._notifications.enqueue_if_absent(
        notification_id=old_id,
        contact_change_id=op_id,
        user_id=user.id,
        channel="email",
        encrypted_recipient="enc-old",
        encrypted_message="enc-msg",
        expires_at=utc_now() + timedelta(days=1),
    )

    first = await service.recover_contact_change(
        user_id=user.id,
        operation_id=op_id,
        purpose=ContactChangePurpose.EMAIL,
        old_identity="casey@example.org",
        target_identity="new@example.org",
        request_id="req-recover-ok",
        client_ip="127.0.0.1",
        actor_principal=principal,
    )
    second = await service.recover_contact_change(
        user_id=user.id,
        operation_id=op_id,
        purpose=ContactChangePurpose.EMAIL,
        old_identity="casey@example.org",
        target_identity="new@example.org",
        request_id="req-recover-ok",
        client_ip="127.0.0.1",
        actor_principal=principal,
    )

    assert first["recovered"] is True
    assert first["notifications_created"] == 1
    assert first["audit_created"] is True
    assert second["recovered"] is True
    assert second["notifications_created"] == 0
    assert second["audit_created"] is False
    assert len(database.store["notification_outbox"]) == 2
    assert len(database.store["auth_audit_events"]) == 1


@pytest.mark.asyncio
async def test_new_stage_consumption_rolls_back_on_notification_insert_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_notification(collection: str, _doc: dict[str, Any]) -> None:
        if collection == "notification_outbox":
            raise RuntimeError("simulated notification permission denied")

    database = InMemoryDatabase(transactional=True, on_insert=fail_notification)
    user, principal, op_id, ch_id, record, challenge, service = _seed_contact_change(
        database, purpose=ContactChangePurpose.EMAIL
    )
    # Seed real active challenge and compute matching OTP digest so consume()
    # runs inside the transaction rather than via a mock.
    code = "123456"
    digest = service._otp_digest(ch_id, user.id, code)
    database.store["auth_otp_active_challenges"] = [
        challenge.model_copy(update={"otp_digest": digest}).to_bson()
    ]
    for doc in database.store["auth_contact_change_challenges"]:
        if doc["stage"] == ContactChangeStage.EXISTING.value:
            doc["consumed_at"] = utc_now()
        else:
            doc["otp_digest"] = digest
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())

    with pytest.raises(RuntimeError, match="simulated notification permission denied"):
        await service.verify_contact_change(
            principal=principal,
            operation_id=op_id,
            challenge_id=ch_id,
            code=code,
            purpose=ContactChangePurpose.EMAIL,
            stage=ContactChangeStage.NEW,
            client_ip="127.0.0.1",
            request_id="req-new-stage-rollback",
        )

    assert database.store["auth_otp_active_challenges"][0]["consumed_at"] is None
    new_cc = next(
        d
        for d in database.store["auth_contact_change_challenges"]
        if d["stage"] == ContactChangeStage.NEW.value
    )
    assert new_cc["consumed_at"] is None
    assert new_cc.get("completed_at") is None
    assert database.store["users"][0]["normalized_email"] == "casey@example.org"
    assert database.store["auth_sessions"][0]["revoked_at"] is None
    assert database.store["notification_outbox"] == []
    assert database.store["auth_audit_events"] == []
