"""Test agent APIs against disposable local MongoDB; no live AI or delivery."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException, Request
from httpx import ASGITransport, AsyncClient
from pymongo import AsyncMongoClient

from app.agents.repository import ensure_agent_schema
from app.config import Settings
from app.dependencies import Principal, get_current_principal
from app.main import create_app

LOCAL_RS = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_agents_drafts_versions_permissions_and_isolation() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")
    name = f"opv_agent_test_{uuid4().hex}"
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
                path = f"/api/v1/organizations/{org}/agents"
                foreign = f"/api/v1/organizations/{foreign_org}/agents"
                assert (await client.get(path)).status_code == 401
                assert (await client.get(path, headers=other)).status_code == 404
                r = await client.get(f"{path}/templates", headers=owner)
                assert r.status_code == 200 and len(r.json()) == 8

                create = {"name": "Sales", "template": "sales"}
                key = {"Idempotency-Key": str(uuid4())}
                r = await client.post(path, headers=owner | key, json=create)
                assert r.status_code == 201
                first = r.json()
                agent = f"{path}/{first['id']}"
                assert first["published_version_id"] is None
                replay = await client.post(path, headers=owner | key, json=create)
                assert replay.status_code == 201
                assert replay.json()["id"] == first["id"]
                conflict = await client.post(
                    path, headers=owner | key, json={**create, "template": "custom"}
                )
                assert conflict.status_code == 409

                r = await client.post(
                    path,
                    headers=owner | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Support", "template": "customer_support"},
                )
                assert r.status_code == 201
                second = r.json()
                assert first["id"] != second["id"]
                assert len((await client.get(path, headers=owner)).json()["items"]) == 2
                assert (await client.get(foreign, headers=other)).json()["items"] == []

                r = await client.get(f"{foreign}/{first['id']}", headers=other)
                assert r.status_code == 404
                r = await client.post(
                    f"{foreign}/{first['id']}/publish",
                    headers=other,
                    json={"revision": 1},
                )
                assert r.status_code == 404

                r = await client.post(
                    f"{agent}/publish", headers=owner, json={"revision": 1}
                )
                assert r.status_code == 200
                published = r.json()
                v1 = published["published_version_id"]
                assert published["version_number"] == 1
                revised = {**published["draft"], "name": "Sales updated"}
                r = await client.put(
                    agent, headers=owner, json={"revision": 2, "draft": revised}
                )
                assert r.status_code == 200
                assert r.json()["published_version_id"] == v1
                r = await client.put(
                    agent, headers=owner, json={"revision": 2, "draft": revised}
                )
                assert r.status_code == 409
                r = await client.get(f"{agent}/versions/{v1}", headers=owner)
                assert r.json()["configuration"]["name"] == "Sales"
                r = await client.post(
                    f"{agent}/publish", headers=owner, json={"revision": 3}
                )
                assert r.status_code == 200
                v2 = r.json()["published_version_id"]
                assert v2 != v1
                r = await client.post(
                    f"{path}/{second['id']}/restore",
                    headers=owner,
                    json={"revision": 1, "version_id": v1},
                )
                assert r.status_code == 404
                r = await client.post(
                    f"{agent}/restore",
                    headers=owner,
                    json={"revision": 4, "version_id": v1},
                )
                assert r.status_code == 200
                assert r.json()["draft"]["name"] == "Sales"
                assert r.json()["published_version_id"] == v2
                r = await client.post(
                    f"{agent}/publish", headers=owner, json={"revision": 5}
                )
                assert r.status_code == 200
                assert r.json()["version_number"] == 3

                db = app.state.mongo_database.db
                # Change role directly only in this disposable test database.
                await db["memberships"].update_one(
                    {"organization_id": org, "user_id": owner_id},
                    {"$set": {"role": "member"}},
                )
                r = await client.post(
                    f"{agent}/archive", headers=owner, json={"revision": 6}
                )
                assert r.status_code == 403
                await db["memberships"].update_one(
                    {"organization_id": org, "user_id": owner_id},
                    {"$set": {"role": "owner"}},
                )
                r = await client.post(
                    f"{agent}/archive", headers=owner, json={"revision": 6}
                )
                assert r.status_code == 200
                assert r.json()["status"] == "archived"
                r = await client.post(
                    f"{agent}/publish", headers=owner, json={"revision": 7}
                )
                assert r.status_code == 409
                assert len((await client.get(path, headers=owner)).json()["items"]) == 1
                r = await client.get(
                    path, headers=owner, params={"include_archived": True}
                )
                assert len(r.json()["items"]) == 2
                assert await db["agent_versions"].count_documents({}) == 3
                assert await db["agent_audit_events"].count_documents({}) == 8
                await ensure_agent_schema(db)
                assert await db["agents"].count_documents({}) == 2
                await db["memberships"].update_one(
                    {"organization_id": org, "user_id": owner_id},
                    {"$set": {"status": "suspended"}},
                )
                assert (await client.get(path, headers=owner)).status_code == 404
    finally:
        local: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        try:
            await local.drop_database(name)
        finally:
            await local.close()
