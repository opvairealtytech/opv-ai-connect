"""Test People APIs against disposable local MongoDB; no live AI or delivery."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException, Request
from httpx import ASGITransport, AsyncClient
from pymongo import AsyncMongoClient

from app.config import Settings
from app.dependencies import Principal, get_current_principal
from app.main import create_app
from app.people.repository import ensure_people_schema

LOCAL_RS = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_people_contacts_leads_and_isolation() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")
    name = f"opv_people_test_{uuid4().hex}"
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
    app = create_app(settings)
    owner_id, other_id = str(uuid4()), str(uuid4())

    # The real OTP/JWT flow was tested in AG-1.1. Here only the identity
    # dependency is replaced; actual workspace membership and DB checks remain.
    async def test_principal(request: Request) -> Principal:
        user_id = request.headers.get("X-Test-Identity")
        if user_id not in (owner_id, other_id):
            raise HTTPException(401, "Authentication required.")
        return Principal(
            user={
                "_id": user_id,
                "status": "active",
                "email_verified": True,
                "phone_verified": True,
            },
            session={"_id": str(uuid4())},
        )

    app.dependency_overrides[get_current_principal] = test_principal
    try:
        async with app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://localhost:8000"
            ) as client:
                owner = {"X-Test-Identity": owner_id}
                other = {"X-Test-Identity": other_id}

                async def workspace(headers: dict[str, str]) -> str:
                    r = await client.post(
                        "/api/v1/organizations",
                        headers=headers | {"Idempotency-Key": str(uuid4())},
                        json={"name": "Test company"},
                    )
                    assert r.status_code == 201
                    return str(r.json()["id"])

                org = await workspace(owner)
                foreign_org = await workspace(other)

                contacts = f"/api/v1/organizations/{org}/contacts"
                leads = f"/api/v1/organizations/{org}/leads"
                foreign = f"/api/v1/organizations/{foreign_org}/contacts"
                payload = {"display_name": "Test Customer", "email": "TEST@example.org"}
                key = {"Idempotency-Key": str(uuid4())}
                assert (await client.get(contacts)).status_code == 401
                assert (await client.get(contacts, headers=other)).status_code == 404
                r = await client.post(contacts, headers=owner | key, json=payload)
                assert r.status_code == 201, r.text
                contact = r.json()
                assert contact["email"] == "test@example.org"
                assert contact["outreach_status"] == "unverified"
                cid = contact["id"]
                r = await client.post(contacts, headers=owner | key, json=payload)
                assert r.json()["id"] == cid
                r = await client.post(
                    contacts,
                    headers=owner | key,
                    json={**payload, "display_name": "Changed"},
                )
                assert r.status_code == 409
                r = await client.post(
                    contacts,
                    headers=owner | {"Idempotency-Key": str(uuid4())},
                    json=payload,
                )
                assert r.status_code == 409
                r = await client.post(
                    foreign,
                    headers=other | {"Idempotency-Key": str(uuid4())},
                    json=payload,
                )
                assert r.status_code == 201
                other_cid = r.json()["id"]
                r = await client.get(f"{foreign}/{cid}", headers=other)
                assert r.status_code == 404
                update = {**payload, "display_name": "Updated Customer", "revision": 1}
                r = await client.put(f"{foreign}/{cid}", headers=other, json=update)
                assert r.status_code == 404
                r = await client.put(f"{contacts}/{cid}", headers=owner, json=update)
                assert r.status_code == 200 and r.json()["revision"] == 2
                r = await client.put(f"{contacts}/{cid}", headers=owner, json=update)
                assert r.status_code == 409
                r = await client.get(contacts, headers=owner, params={"q": "Updated"})
                assert [c["id"] for c in r.json()["items"]] == [cid]
                r = await client.get(contacts, headers=owner, params={"q": ".*"})
                assert r.json()["items"] == []
                assert (
                    await client.post(
                        leads,
                        headers=owner | {"Idempotency-Key": str(uuid4())},
                        json={"contact_id": other_cid, "title": "Foreign lead"},
                    )
                ).status_code == 404
                for title in ("Plot enquiry", "Villa enquiry"):
                    r = await client.post(
                        leads,
                        headers=owner | {"Idempotency-Key": str(uuid4())},
                        json={"contact_id": cid, "title": title},
                    )
                    assert r.status_code == 201
                lead = r.json()
                r = await client.put(
                    f"{leads}/{lead['id']}",
                    headers=owner,
                    json={"title": lead["title"], "stage": "qualified", "revision": 1},
                )
                assert r.status_code == 200 and r.json()["stage"] == "qualified"
                r = await client.get(leads, headers=owner, params={"contact_id": cid})
                assert len(r.json()["items"]) == 2
                r = await client.get(
                    leads, headers=owner, params={"stage": "qualified"}
                )
                assert len(r.json()["items"]) == 1
                db = app.state.mongo_database.db
                await db["memberships"].update_one(
                    {"organization_id": org, "user_id": owner_id},
                    {"$set": {"role": "member"}},
                )
                assert (await client.get(contacts, headers=owner)).status_code == 200
                assert (
                    await client.post(
                        contacts,
                        headers=owner | {"Idempotency-Key": str(uuid4())},
                        json={"display_name": "Other", "email": "other@example.org"},
                    )
                ).status_code == 403
                await ensure_people_schema(db)
                assert await db["contacts"].count_documents({}) == 2
                assert await db["leads"].count_documents({}) == 2
                assert await db["communication_outbox"].count_documents({}) == 0
    finally:
        local: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        try:
            await local.drop_database(name)
        finally:
            await local.close()
