"""Real auth + workspace API tests, strictly on a disposable loopback RS."""

from __future__ import annotations

import os
import re
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pymongo import AsyncMongoClient
from pymongo.errors import OperationFailure

from app.communication.email import MockEmailSender
from app.communication.sms import MockSmsSender
from app.config import Settings
from app.database import utc_now
from app.main import create_app
from app.organizations.repository import (
    OrganizationRepository,
    ensure_organization_schema,
)

# Intentionally do not read a configurable URI or the private .env.
LOCAL_RS = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_organization_create_list_idempotency_and_isolation() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")
    name = f"opv_workspace_test_{uuid4().hex}"
    settings = Settings(
        _env_file=None,
        environment="testing",
        mongodb_enabled=True,
        mongodb_uri=LOCAL_RS,
        mongodb_database=name,
        auth_worker_mongodb_uri=None,
        auth_jwt_secret="j" * 40,
        auth_otp_secret="o" * 40,
        auth_delivery_encryption_key=Fernet.generate_key().decode(),
        auth_email_provider="mock",
        auth_sms_provider="mock",
        communication_worker_enabled=False,
        cors_origins=("http://localhost:3000",),
    )
    email = MockEmailSender()
    sms = MockSmsSender()
    app = create_app(settings, email_sender_override=email, sms_sender_override=sms)
    path = "/api/v1/organizations"
    headers = {"Origin": "http://localhost:3000"}
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app)

            async def register(address: str, phone: str) -> str:
                async with AsyncClient(
                    transport=transport,
                    base_url="http://localhost:8000",
                    headers=headers,
                ) as client:
                    response = await client.post(
                        "/api/v1/auth/register/start",
                        json={
                            "email": address,
                            "first_name": "Test",
                            "last_name": "Owner",
                            "country_code": "IN",
                            "company_website": "https://example.org",
                            "marketing_consent": False,
                            "terms_accepted": True,
                        },
                    )
                    assert response.status_code == 200
                    challenge = response.json()["challenge_id"]
                    assert await app.state.communication_worker.run_once() == 1
                    code = re.search(r"\b\d{6}\b", email.sent[-1].text)
                    assert code is not None
                    response = await client.post(
                        "/api/v1/auth/register/verify-email",
                        json={"challenge_id": challenge, "code": code.group()},
                    )
                    assert response.status_code == 200
                    response = await client.post(
                        "/api/v1/auth/register/phone",
                        json={"country_code": "IN", "phone_number": phone},
                    )
                    assert response.status_code == 200
                    challenge = response.json()["challenge_id"]
                    assert await app.state.communication_worker.run_once() == 1
                    response = await client.post(
                        "/api/v1/auth/register/verify-phone",
                        json={"challenge_id": challenge, "code": sms.sent[-1].code},
                    )
                    assert response.status_code == 200
                    return str(response.json()["access_token"])

            a = await register("owner-a@example.org", "9876543210")
            b = await register("owner-b@example.org", "9876543211")
            owner = {"Authorization": f"Bearer {a}"}
            other = {"Authorization": f"Bearer {b}"}
            key = str(uuid4())
            async with AsyncClient(
                transport=transport,
                base_url="http://localhost:8000",
                headers=headers,
            ) as client:
                assert (await client.get(path)).status_code == 401
                r = await client.post(
                    path,
                    headers=owner | {"Idempotency-Key": key},
                    json={"name": "OPV Realty"},
                )
                assert r.status_code == 201
                first = r.json()
                assert first["role"] == "owner"
                assert first["name"] == "OPV Realty"
                assert set(first) == {"id", "name", "role", "created_at"}
                id_ = first["id"]
                r = await client.post(
                    path,
                    headers=owner | {"Idempotency-Key": key},
                    json={"name": "OPV Realty"},
                )
                assert r.status_code == 201 and r.json()["id"] == id_
                r = await client.post(
                    path,
                    headers=owner | {"Idempotency-Key": key},
                    json={"name": "Different payload"},
                )
                assert r.status_code == 409
                r = await client.post(
                    path,
                    headers=owner | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Another workspace"},
                )
                assert r.status_code == 201
                assert r.json()["id"] != id_
                r = await client.get(f"{path}/{id_}", headers=owner)
                assert r.status_code == 200
                r = await client.get(f"{path}/{id_}", headers=other)
                assert r.status_code == 404
                assert (await client.get(path, headers=other)).json()["items"] == []
                r = await client.get(path, headers=owner, params={"limit": 1})
                assert r.status_code == 200
                assert len(r.json()["items"]) == 1
                assert r.json()["next_offset"] == 1
                r = await client.post(
                    path,
                    headers=other | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Forged", "role": "owner", "created_by": id_},
                )
                assert r.status_code == 422
                db = app.state.mongo_database.db
                assert await db["organizations"].count_documents({}) == 2
                assert await db["memberships"].count_documents({}) == 2
                assert (
                    await db["memberships"].count_documents(
                        {"organization_id": id_, "role": "owner"}
                    )
                    == 1
                )
                # Startup is additive and repeatable on an existing schema.
                await ensure_organization_schema(db)
                assert await db["organizations"].count_documents({}) == 2

                # A failed membership insert rolls back the workspace insert.
                database = app.state.mongo_database
                repo = OrganizationRepository(db)
                failed_id = str(uuid4())
                now = utc_now()
                with pytest.raises(OperationFailure):
                    async with database.transaction() as session:
                        await repo.create(
                            {
                                "_id": failed_id,
                                "name": "Rollback test",
                                "created_by": str(uuid4()),
                                "creation_key": str(uuid4()),
                                "status": "active",
                                "created_at": now,
                            },
                            {
                                "_id": str(uuid4()),
                                "organization_id": failed_id,
                                "user_id": str(uuid4()),
                                "role": "invalid-role",
                                "status": "active",
                                "created_at": now,
                            },
                            session=session,
                        )
                assert (
                    await db["organizations"].count_documents({"_id": failed_id}) == 0
                )

                # A suspended membership must fail closed, even with a valid JWT.
                await db["memberships"].update_one(
                    {"organization_id": id_}, {"$set": {"status": "suspended"}}
                )
                r = await client.get(f"{path}/{id_}", headers=owner)
                assert r.status_code == 404
    finally:
        local: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        try:
            await local.drop_database(name)
        finally:
            await local.close()
