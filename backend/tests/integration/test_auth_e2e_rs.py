"""End-to-end integration tests against real local MongoDB replica set."""

from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pymongo import AsyncMongoClient

from app.communication.email import MockEmailSender
from app.communication.sms import MockSmsSender
from app.config import Settings
from app.database import utc_now
from app.main import create_app

LOCAL_RS_URI = os.environ.get(
    "OPV_LOCAL_RS_URI",
    "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true",
)


def _extract_otp(text: str) -> str:
    match = re.search(r"\b(\d{6})\b", text)
    assert match is not None, f"No 6-digit OTP found in: {text}"
    return match.group(1)


@asynccontextmanager
async def _test_app(
    db_name: str,
    *,
    email_sender: MockEmailSender,
    sms_sender: MockSmsSender,
    resend_cooldown: int = 60,
    max_attempts: int = 5,
    step_up_minutes: int = 15,
) -> AsyncIterator[tuple[AsyncClient, object]]:
    settings = Settings(
        _env_file=None,
        environment="testing",
        mongodb_enabled=True,
        mongodb_uri=LOCAL_RS_URI,
        mongodb_database=db_name,
        auth_jwt_secret="j" * 40,
        auth_otp_secret="o" * 40,
        auth_delivery_encryption_key=Fernet.generate_key().decode(),
        auth_email_provider="mock",
        auth_sms_provider="mock",
        communication_worker_enabled=False,
        auth_otp_resend_cooldown_seconds=resend_cooldown,
        auth_otp_max_attempts=max_attempts,
        auth_step_up_max_age_minutes=step_up_minutes,
        cors_origins=("http://localhost:3000",),
    )
    app = create_app(
        settings,
        email_sender_override=email_sender,
        sms_sender_override=sms_sender,
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://localhost:8000",
            headers={"Origin": "http://localhost:3000"},
        ) as client:
            yield client, app


async def _run_worker(app: object) -> int:
    worker = app.state.communication_worker  # type: ignore[attr-defined]
    return int(await worker.run_once())


@pytest_asyncio.fixture
async def fresh_db_name() -> AsyncIterator[str]:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "true").lower() != "true":
        pytest.skip("OPV_RUN_LOCAL_RS_TEST is false")
    name = f"opv_auth_test_{uuid4().hex[:12]}"
    yield name
    client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS_URI)
    await client.drop_database(name)
    await client.close()


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_full_registration_recovery_and_duplicate_rejection(
    fresh_db_name: str,
) -> None:
    email_sender = MockEmailSender()
    sms_sender = MockSmsSender()

    async with _test_app(
        fresh_db_name, email_sender=email_sender, sms_sender=sms_sender
    ) as (client, app):
        db = app.state.mongo_database.db  # type: ignore[attr-defined]

        # 1. Check email eligible
        r = await client.post(
            "/api/v1/auth/register/check-email",
            json={"email": "founder@acme.example"},
        )
        assert r.status_code == 200
        assert r.json()["eligible"] is True

        # 2. Start registration (creates pending registration, NOT permanent user)
        r = await client.post(
            "/api/v1/auth/register/start",
            json={
                "email": "founder@acme.example",
                "first_name": "Asha",
                "last_name": "Rao",
                "country_code": "IN",
                "company_website": "https://acme.example",
                "marketing_consent": True,
                "terms_accepted": True,
            },
        )
        assert r.status_code == 200
        email_ch1 = r.json()["challenge_id"]
        assert await db["users"].count_documents({}) == 0
        assert await db["pending_registrations"].count_documents({}) == 1

        # Deliver email OTP via unified worker
        assert await _run_worker(app) == 1
        assert len(email_sender.sent) == 1
        old_email_otp = _extract_otp(email_sender.sent[0].text)

        # 3. Change email during registration -> invalidates old OTP
        r = await client.post(
            "/api/v1/auth/register/change-email",
            json={"email": "asha.rao@acme.example"},
        )
        assert r.status_code == 200
        email_ch2 = r.json()["challenge_id"]
        assert await _run_worker(app) == 1
        new_email_otp = _extract_otp(email_sender.sent[1].text)

        # Old OTP & old challenge must fail
        r = await client.post(
            "/api/v1/auth/register/verify-email",
            json={"challenge_id": email_ch1, "code": old_email_otp},
        )
        assert r.status_code == 422

        # Wrong code increments attempts and rejects
        r = await client.post(
            "/api/v1/auth/register/verify-email",
            json={"challenge_id": email_ch2, "code": "000000"},
        )
        assert r.status_code == 422

        # Verify new email OTP
        r = await client.post(
            "/api/v1/auth/register/verify-email",
            json={"challenge_id": email_ch2, "code": new_email_otp},
        )
        assert r.status_code == 200
        assert r.json()["email_verified"] is True

        # Replay of consumed email OTP must fail
        r = await client.post(
            "/api/v1/auth/register/verify-email",
            json={"challenge_id": email_ch2, "code": new_email_otp},
        )
        assert r.status_code == 422

        # 4. Resume registration (simulates browser refresh) & edit non-email details
        r = await client.get("/api/v1/auth/register/resume")
        assert r.status_code == 200
        assert r.json()["step"] == "phone"
        assert r.json()["email_verified"] is True

        r = await client.put(
            "/api/v1/auth/register/details",
            json={
                "first_name": "Asha",
                "last_name": "Sharma",
                "country_code": "IN",
                "company_website": "https://acme.example",
                "marketing_consent": False,
            },
        )
        assert r.status_code == 200
        assert r.json()["email_verified"] is True

        # Still zero permanent users!
        assert await db["users"].count_documents({}) == 0

        # 5. Request phone OTP & change phone -> invalidates old phone OTP
        r = await client.post(
            "/api/v1/auth/register/phone",
            json={"country_code": "IN", "phone_number": "9876543210"},
        )
        assert r.status_code == 200
        phone_ch1 = r.json()["challenge_id"]
        assert await _run_worker(app) == 1
        old_sms_otp = sms_sender.sent[0].code

        r = await client.post(
            "/api/v1/auth/register/change-phone",
            json={"country_code": "IN", "phone_number": "9876543211"},
        )
        assert r.status_code == 200
        phone_ch2 = r.json()["challenge_id"]
        assert await _run_worker(app) == 1
        new_sms_otp = sms_sender.sent[1].code

        # Old phone OTP rejected
        r = await client.post(
            "/api/v1/auth/register/verify-phone",
            json={"challenge_id": phone_ch1, "code": old_sms_otp},
        )
        assert r.status_code == 422

        # Resume at phone-code step
        r = await client.get("/api/v1/auth/register/resume")
        assert r.status_code == 200
        assert r.json()["step"] == "phone-code"
        assert r.json()["phone_number"] == "+919876543211"

        # 6. Verify phone -> atomic permanent user creation + pending cleanup + session
        r = await client.post(
            "/api/v1/auth/register/verify-phone",
            json={"challenge_id": phone_ch2, "code": new_sms_otp},
        )
        assert r.status_code == 200
        tokens = r.json()
        assert tokens["access_token"]
        assert await db["users"].count_documents({}) == 1
        assert await db["pending_registrations"].count_documents({}) == 0

        # 7. Profile reflects edited details
        me = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        assert me.status_code == 200
        assert me.json()["full_name"] == "Asha Sharma"
        assert me.json()["phone_number"] == "+919876543211"

        # 8. Duplicate email & mobile rejected
        dup_email = await client.post(
            "/api/v1/auth/register/check-email",
            json={"email": "asha.rao@acme.example"},
        )
        assert dup_email.status_code == 200
        assert dup_email.json()["eligible"] is False

        dup_start = await client.post(
            "/api/v1/auth/register/start",
            json={
                "email": "asha.rao@acme.example",
                "first_name": "Other",
                "last_name": "User",
                "country_code": "IN",
                "company_website": "https://other.example",
                "marketing_consent": False,
                "terms_accepted": True,
            },
        )
        assert dup_start.status_code == 409


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_login_profile_contact_change_sessions_and_restart_persistence(
    fresh_db_name: str,
) -> None:
    email_sender = MockEmailSender()
    sms_sender = MockSmsSender()

    # Phase 1: Register user
    async with _test_app(
        fresh_db_name, email_sender=email_sender, sms_sender=sms_sender
    ) as (client, app):
        r = await client.post(
            "/api/v1/auth/register/start",
            json={
                "email": "user1@acme.example",
                "first_name": "Ravi",
                "last_name": "Kumar",
                "country_code": "IN",
                "company_website": "https://acme.example",
                "marketing_consent": False,
                "terms_accepted": True,
            },
        )
        assert r.status_code == 200
        await _run_worker(app)
        r = await client.post(
            "/api/v1/auth/register/verify-email",
            json={
                "challenge_id": r.json()["challenge_id"],
                "code": _extract_otp(email_sender.sent[-1].text),
            },
        )
        assert r.status_code == 200
        r = await client.post(
            "/api/v1/auth/register/phone",
            json={"country_code": "IN", "phone_number": "9876500001"},
        )
        assert r.status_code == 200
        await _run_worker(app)
        r = await client.post(
            "/api/v1/auth/register/verify-phone",
            json={
                "challenge_id": r.json()["challenge_id"],
                "code": sms_sender.sent[-1].code,
            },
        )
        assert r.status_code == 200
        access = r.json()["access_token"]
        csrf = r.json()["csrf_token"]

        # Update personal details
        upd = await client.put(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {access}"},
            json={
                "first_name": "Ravi",
                "last_name": "Verma",
                "country_code": "IN",
                "company_website": "https://verma.example",
                "marketing_consent": True,
            },
        )
        assert upd.status_code == 200
        assert upd.json()["full_name"] == "Ravi Verma"

        # Step-up + secure email change
        cc_req = await client.post(
            "/api/v1/auth/contact-change/request",
            headers={"Authorization": f"Bearer {access}"},
            json={"channel": "email", "new_email": "ravi.new@acme.example"},
        )
        assert cc_req.status_code == 200
        await _run_worker(app)
        cc_data = cc_req.json()
        cc_ver = await client.post(
            "/api/v1/auth/contact-change/verify",
            headers={"Authorization": f"Bearer {access}"},
            json={
                "request_id": cc_data["request_id"],
                "challenge_id": cc_data["challenge_id"],
                "code": _extract_otp(email_sender.sent[-1].text),
            },
        )
        assert cc_ver.status_code == 200
        assert cc_ver.json()["email"] == "ravi.new@acme.example"

        # Security notices queued for old + new email
        assert await _run_worker(app) == 2

        # Secure mobile change
        mob_req = await client.post(
            "/api/v1/auth/contact-change/request",
            headers={"Authorization": f"Bearer {access}"},
            json={
                "channel": "phone",
                "country_code": "IN",
                "new_phone_number": "9876500002",
            },
        )
        assert mob_req.status_code == 200
        await _run_worker(app)
        mob_data = mob_req.json()
        mob_ver = await client.post(
            "/api/v1/auth/contact-change/verify",
            headers={"Authorization": f"Bearer {access}"},
            json={
                "request_id": mob_data["request_id"],
                "challenge_id": mob_data["challenge_id"],
                "code": sms_sender.sent[-1].code,
            },
        )
        assert mob_ver.status_code == 200
        assert mob_ver.json()["phone_number"] == "+919876500002"

        # Refresh session works
        ref = await client.post(
            "/api/v1/auth/refresh",
            headers={"X-CSRF-Token": csrf},
        )
        assert ref.status_code == 200
        access = ref.json()["access_token"]
        csrf = ref.json()["csrf_token"]

        # Sessions & login history
        sess = await client.get(
            "/api/v1/auth/sessions",
            headers={"Authorization": f"Bearer {access}"},
        )
        assert sess.status_code == 200
        assert len(sess.json()) == 1

        hist = await client.get(
            "/api/v1/auth/login-history",
            headers={"Authorization": f"Bearer {access}"},
        )
        assert hist.status_code == 200
        assert len(hist.json()) >= 3

        # Logout
        lo = await client.post(
            "/api/v1/auth/logout",
            headers={
                "Authorization": f"Bearer {access}",
                "X-CSRF-Token": csrf,
            },
        )
        assert lo.status_code == 204

    # Phase 2: Restart app against same DB -> old contacts rejected, new login works
    async with _test_app(
        fresh_db_name, email_sender=email_sender, sms_sender=sms_sender
    ) as (client2, app2):
        # Old email should not send OTP
        before_emails = len(email_sender.sent)
        old_login = await client2.post(
            "/api/v1/auth/login/request-otp",
            json={"channel": "email", "email": "user1@acme.example"},
        )
        assert old_login.status_code == 200
        await _run_worker(app2)
        assert len(email_sender.sent) == before_emails

        # New email logs in
        new_login = await client2.post(
            "/api/v1/auth/login/request-otp",
            json={"channel": "email", "email": "ravi.new@acme.example"},
        )
        assert new_login.status_code == 200
        await _run_worker(app2)
        assert len(email_sender.sent) == before_emails + 1
        v_email = await client2.post(
            "/api/v1/auth/login/verify-otp",
            json={
                "challenge_id": new_login.json()["challenge_id"],
                "code": _extract_otp(email_sender.sent[-1].text),
            },
        )
        assert v_email.status_code == 200

        # New phone logs in
        before_sms = len(sms_sender.sent)
        p_login = await client2.post(
            "/api/v1/auth/login/request-otp",
            json={
                "channel": "phone",
                "country_code": "IN",
                "phone_number": "9876500002",
            },
        )
        assert p_login.status_code == 200
        await _run_worker(app2)
        assert len(sms_sender.sent) == before_sms + 1
        v_phone = await client2.post(
            "/api/v1/auth/login/verify-otp",
            json={
                "challenge_id": p_login.json()["challenge_id"],
                "code": sms_sender.sent[-1].code,
            },
        )
        assert v_phone.status_code == 200
        token2 = v_phone.json()["access_token"]
        csrf2 = v_phone.json()["csrf_token"]

        # Expired OTP rejected
        db2 = app2.state.mongo_database.db  # type: ignore[attr-defined]
        exp_req = await client2.post(
            "/api/v1/auth/login/request-otp",
            json={"channel": "email", "email": "ravi.new@acme.example"},
        )
        exp_ch_id = exp_req.json()["challenge_id"]
        await _run_worker(app2)
        exp_code = _extract_otp(email_sender.sent[-1].text)
        await db2["otp_challenges"].update_one(
            {"_id": exp_ch_id},
            {"$set": {"expires_at": utc_now() - timedelta(seconds=5)}},
        )
        exp_ver = await client2.post(
            "/api/v1/auth/login/verify-otp",
            json={"challenge_id": exp_ch_id, "code": exp_code},
        )
        assert exp_ver.status_code == 422

        # Logout all revokes all sessions
        la = await client2.post(
            "/api/v1/auth/logout-all",
            headers={
                "Authorization": f"Bearer {token2}",
                "X-CSRF-Token": csrf2,
            },
        )
        assert la.status_code == 204
        me_after = await client2.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token2}"},
        )
        assert me_after.status_code == 401
