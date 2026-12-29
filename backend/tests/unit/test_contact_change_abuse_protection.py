"""Phase D1 security regression tests for contact-change OTP abuse protection."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from bson import ObjectId
from fastapi import HTTPException

from app.db.base import utc_now
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.models import (
    ContactChangePurpose,
    ContactChangeStage,
    OtpDeliveryStatus,
    OtpPurpose,
)
from app.modules.auth.service import AuthPrincipal
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from tests.unit.test_auth_runtime import build_auth_service
from tests.unit.test_contact_change_atomicity import (
    InMemoryCollection,
    InMemoryDatabase,
)


class _RateLimitInMemoryCollection(InMemoryCollection):
    async def find_one_and_update(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        *,
        upsert: bool = False,
        return_document: bool = True,
        session: object | None = None,
    ) -> dict[str, Any] | None:
        del return_document
        self._record_session("find_one_and_update", session)
        for doc in self._store[self._name]:
            if self._matches(doc, query):
                if "$inc" in update:
                    for key, delta in update["$inc"].items():
                        doc[key] = int(doc.get(key, 0)) + int(delta)
                if "$set" in update:
                    doc.update(update["$set"])
                return dict(doc)
        if not upsert:
            return None
        new_doc: dict[str, Any] = {"_id": ObjectId(), **query}
        if "$setOnInsert" in update:
            new_doc.update(update["$setOnInsert"])
        if "$set" in update:
            new_doc.update(update["$set"])
        if "$inc" in update:
            for key, delta in update["$inc"].items():
                new_doc[key] = int(new_doc.get(key, 0)) + int(delta)
        self._store[self._name].append(new_doc)
        return dict(new_doc)

    async def update_one(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        *,
        session: object | None = None,
    ) -> Any:
        self._record_session("update_one", session)
        modified = 0
        for doc in self._store[self._name]:
            if self._matches(doc, query):
                if "$inc" in update:
                    for key, delta in update["$inc"].items():
                        doc[key] = int(doc.get(key, 0)) + int(delta)
                if "$set" in update:
                    doc.update(update["$set"])
                modified += 1
                break
        return type("Result", (), {"modified_count": modified})()

    @staticmethod
    def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, expected in query.items():
            if key == "$or":
                if not any(
                    _RateLimitInMemoryCollection._matches(doc, clause)
                    for clause in expected
                ):
                    return False
                continue
            actual = doc.get(key)
            if isinstance(expected, dict):
                for op, val in expected.items():
                    if op == "$gt":
                        if not isinstance(actual, datetime) or not isinstance(
                            val, datetime
                        ):
                            return False
                        if actual <= val:
                            return False
                    elif op == "$lt":
                        if not isinstance(actual, int) or not isinstance(val, int):
                            return False
                        if actual >= val:
                            return False
                    elif op == "$in":
                        if actual not in val:
                            return False
                    elif op == "$ne":
                        if actual == val:
                            return False
                    elif op == "$exists":
                        exists = key in doc
                        if exists != bool(val):
                            return False
            elif actual != expected:
                return False
        return True


def _build_abuse_env() -> tuple[InMemoryDatabase, UserDocument, AuthPrincipal, Any]:
    database = InMemoryDatabase(transactional=True)
    for name in (
        "auth_rate_limits",
        "auth_otp_active_challenges",
        "auth_otp_delivery_outbox",
        "auth_contact_change_challenges",
        "auth_audit_events",
        "users",
    ):
        database.store.setdefault(name, [])
        database._collections[name] = _RateLimitInMemoryCollection(
            database.store,
            name,
            session_log=database.session_log,
        )
    service = build_auth_service(cast(Any, database))
    now = datetime.now(UTC)
    user = UserDocument(
        id=ObjectId(),
        email="owner@example.org",
        normalized_email="owner@example.org",
        full_name="Owner User",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    database.store["users"].append(user.to_bson())
    from app.modules.auth.models import AuthSessionDocument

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
    principal = AuthPrincipal(user=user, session=session, scope="full")
    return database, user, principal, service


@pytest.mark.asyncio
async def test_request_defers_new_stage_otp_until_existing_verified() -> None:
    database, _user, principal, service = _build_abuse_env()

    op_id, ch_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="next@example.org",
        client_ip="127.0.0.1",
        request_id="req-defer-1",
    )

    assert op_id and ch_id
    # Only existing stage is created and enqueued on request.
    assert [c["stage"] for c in database.store["auth_contact_change_challenges"]] == [
        ContactChangeStage.EXISTING.value
    ]
    assert len(database.store["auth_otp_delivery_outbox"]) == 1
    existing_delivery = database.store["auth_otp_delivery_outbox"][0]
    assert existing_delivery["contact_stage"] == ContactChangeStage.EXISTING.value
    assert existing_delivery["generation"] == 1

    # Decrypt existing OTP and verify existing stage -> new stage now created
    # atomically in a transaction.
    code = service._delivery_cipher.decrypt(
        existing_delivery["encrypted_code"],
        kind="otp",
        challenge_id=ch_id,
        channel="email",
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL.value,
    )
    stage, continuation = await service.verify_contact_change_by_challenge(
        principal=principal,
        operation_id=op_id,
        challenge_id=ch_id,
        code=code,
        client_ip="127.0.0.1",
        request_id="req-defer-2",
    )
    assert stage is ContactChangeStage.EXISTING
    assert continuation and len(continuation) == 32
    assert len(database.store["auth_contact_change_challenges"]) == 2
    assert len(database.store["auth_otp_delivery_outbox"]) == 2
    assert (
        database.store["auth_otp_delivery_outbox"][1]["contact_stage"]
        == ContactChangeStage.NEW.value
    )


@pytest.mark.asyncio
async def test_verify_contact_change_enforces_atomic_attempt_limits() -> None:
    database, _user, principal, service = _build_abuse_env()
    op_id, ch_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="next@example.org",
        client_ip="127.0.0.1",
        request_id="req-brute-init",
    )

    for attempt in range(service._settings.auth_otp_max_attempts):
        with pytest.raises(HTTPException) as exc:
            await service.verify_contact_change_by_challenge(
                principal=principal,
                operation_id=op_id,
                challenge_id=ch_id,
                code="000000",
                client_ip="127.0.0.1",
                request_id=f"req-brute-{attempt}",
            )
        assert exc.value.status_code == 400

    assert (
        database.store["auth_otp_active_challenges"][0]["attempt_count"]
        == service._settings.auth_otp_max_attempts
    )
    assert (
        database.store["auth_contact_change_challenges"][0]["attempt_count"]
        == service._settings.auth_otp_max_attempts
    )


@pytest.mark.asyncio
async def test_request_and_resend_cooldown_cannot_be_bypassed_by_new_operation_id() -> (
    None
):
    database, _user, principal, service = _build_abuse_env()
    op_id, _ch_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="next@example.org",
        client_ip="127.0.0.1",
        request_id="req-cooldown-1",
    )

    # A second request immediately fails cooldown even though it would generate
    # a brand-new operation_id.
    with pytest.raises(HTTPException) as exc:
        await service.request_contact_change(
            principal=principal,
            purpose=ContactChangePurpose.EMAIL,
            new_identity="other@example.org",
            client_ip="127.0.0.1",
            request_id="req-cooldown-2",
        )
    assert exc.value.status_code == 429

    # Resend on the existing operation also shares the user-scoped cooldown.
    with pytest.raises(HTTPException) as resend_exc:
        await service.resend_contact_change(
            principal=principal,
            operation_id=op_id,
            stage=ContactChangeStage.EXISTING,
            purpose=ContactChangePurpose.EMAIL,
            client_ip="127.0.0.1",
            request_id="req-resend-cooldown",
        )
    assert resend_exc.value.status_code == 429


@pytest.mark.asyncio
async def test_resend_increments_generation_and_suppresses_prior_delivery() -> None:
    database, _user, principal, service = _build_abuse_env()
    op_id, first_ch = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="next@example.org",
        client_ip="127.0.0.1",
        request_id="req-gen-1",
    )
    # Clear cooldown counter to test resend generation fencing directly.
    database.store["auth_rate_limits"].clear()

    second_ch = await service.resend_contact_change(
        principal=principal,
        operation_id=op_id,
        stage=ContactChangeStage.EXISTING,
        purpose=ContactChangePurpose.EMAIL,
        client_ip="127.0.0.1",
        request_id="req-gen-2",
    )

    assert second_ch != first_ch
    assert len(database.store["auth_otp_delivery_outbox"]) == 2
    first_delivery, second_delivery = database.store["auth_otp_delivery_outbox"]
    assert first_delivery["status"] == OtpDeliveryStatus.SUPPRESSED.value
    assert first_delivery["generation"] == 1
    assert second_delivery["status"] == OtpDeliveryStatus.PENDING_DELIVERY.value
    assert second_delivery["generation"] == 2


@pytest.mark.asyncio
async def test_verify_unknown_challenge_is_rate_limited_and_audited() -> None:
    database, _user, principal, service = _build_abuse_env()
    with pytest.raises(HTTPException) as exc:
        await service.verify_contact_change_by_challenge(
            principal=principal,
            operation_id="o" * 32,
            challenge_id="u" * 32,
            code="123456",
            client_ip="127.0.0.1",
            request_id="req-unknown-ch",
        )
    assert exc.value.status_code == 400
    assert any(
        e["event_type"] == AuthAuditEventType.CONTACT_CHANGE_FAILED.value
        and e["reason_code"] == "contact_change_challenge_mismatch"
        for e in database.store["auth_audit_events"]
    )
    assert any(
        r["scope"] == "contact_change_verify:identity"
        for r in database.store["auth_rate_limits"]
    )


@pytest.mark.asyncio
async def test_duplicate_target_suppresses_new_stage_without_enumerating() -> None:
    database, _user, principal, service = _build_abuse_env()
    now = utc_now()
    other_user = UserDocument(
        id=ObjectId(),
        email="taken@example.org",
        normalized_email="taken@example.org",
        full_name="Other User",
        email_verified_at=now,
        phone_number="+447911123499",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    database.store["users"].append(other_user.to_bson())

    op_id, ch_id = await service.request_contact_change(
        principal=principal,
        purpose=ContactChangePurpose.EMAIL,
        new_identity="taken@example.org",
        client_ip="127.0.0.1",
        request_id="req-enum-1",
    )
    existing_delivery = database.store["auth_otp_delivery_outbox"][0]
    code = service._delivery_cipher.decrypt(
        existing_delivery["encrypted_code"],
        kind="otp",
        challenge_id=ch_id,
        channel="email",
        purpose=OtpPurpose.CONTACT_EXISTING_EMAIL.value,
    )
    stage, continuation = await service.verify_contact_change_by_challenge(
        principal=principal,
        operation_id=op_id,
        challenge_id=ch_id,
        code=code,
        client_ip="127.0.0.1",
        request_id="req-enum-2",
    )
    assert stage is ContactChangeStage.EXISTING
    assert continuation and len(continuation) == 32
    # No new-stage OTP delivery was ever created for the already-registered user.
    assert len(database.store["auth_otp_delivery_outbox"]) == 1
    assert any(
        e["reason_code"] == "contact_change_target_unavailable"
        for e in database.store["auth_audit_events"]
    )
