"""AG-4 local RS integration tests for Callback Agent, Knowledge, & Enquiries."""

from __future__ import annotations

import base64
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

LOCAL_RS = os.environ.get(
    "OPV_LOCAL_RS_URI",
    "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true",
)


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_ag4_callback_knowledge_and_enquiry_end_to_end() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")

    db_name = f"opv_ag4_test_{uuid4().hex[:12]}"
    settings = Settings(
        _env_file=None,
        environment="testing",
        mongodb_enabled=True,
        mongodb_uri=LOCAL_RS,
        mongodb_database=db_name,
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

                org_res = await client.post(
                    "/api/v1/organizations",
                    headers=owner | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Acme Realty"},
                )
                assert org_res.status_code == 201
                org_id = str(org_res.json()["id"])

                other_org_res = await client.post(
                    "/api/v1/organizations",
                    headers=other | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Other Org"},
                )
                assert other_org_res.status_code == 201

                # 1. Create shared knowledge sources (manual + uploaded txt)
                kb1 = await client.post(
                    f"/api/v1/organizations/{org_id}/knowledge/sources/text",
                    headers=owner,
                    json={
                        "title": "Pricing FAQ",
                        "source_type": "faq",
                        "content": (
                            "Two-bedroom apartments start at 85 lakhs in Hyderabad."
                        ),
                    },
                )
                assert kb1.status_code == 201
                kb1_id = kb1.json()["id"]
                assert kb1.json()["status"] == "ready"
                assert kb1.json()["chunk_count"] >= 1

                txt_b64 = base64.b64encode(
                    b"Site visits are available Monday to Saturday 10am to 6pm."
                ).decode("ascii")
                kb2 = await client.post(
                    f"/api/v1/organizations/{org_id}/knowledge/sources/upload",
                    headers=owner,
                    json={
                        "title": "Visit Hours",
                        "filename": "hours.txt",
                        "content_base64": txt_b64,
                    },
                )
                assert kb2.status_code == 201
                assert kb2.json()["status"] == "ready"

                # Reject SSRF website URL
                bad_web = await client.post(
                    f"/api/v1/organizations/{org_id}/knowledge/sources/website",
                    headers=owner,
                    json={"title": "Bad", "url": "http://127.0.0.1:8000/"},
                )
                assert bad_web.status_code == 422

                # Cross-workspace isolation on knowledge
                cross_kb = await client.get(
                    f"/api/v1/organizations/{org_id}/knowledge/sources",
                    headers=other,
                )
                assert cross_kb.status_code == 404

                # 2. Create two agents & assign shared knowledge to both
                a1 = await client.post(
                    f"/api/v1/organizations/{org_id}/agents",
                    headers=owner | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Callback Maya", "template": "instant_callback"},
                )
                assert a1.status_code == 201
                a1_data = a1.json()
                assert a1_data["draft"]["callback_config"] is not None

                a2 = await client.post(
                    f"/api/v1/organizations/{org_id}/agents",
                    headers=owner | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Receptionist", "template": "receptionist"},
                )
                assert a2.status_code == 201

                assign = await client.put(
                    f"/api/v1/organizations/{org_id}/knowledge/sources/{kb1_id}/assign",
                    headers=owner,
                    json={"agent_ids": [a1_data["id"], a2.json()["id"]]},
                )
                assert assign.status_code == 200
                assert len(assign.json()["assigned_agent_ids"]) == 2

                # Lexical retrieval scoped to agent 1
                ret = await client.post(
                    f"/api/v1/organizations/{org_id}/knowledge/retrieve",
                    headers=owner,
                    json={"query": "Hyderabad apartments", "agent_id": a1_data["id"]},
                )
                assert ret.status_code == 200
                assert ret.json()["retrieval_mode"] == "lexical"
                assert ret.json()["semantic_embeddings_configured"] is False
                assert len(ret.json()["hits"]) == 1

                # Save callback config + publish without activating live calls
                updated_draft = {
                    **a1_data["draft"],
                    "knowledge_source_ids": [kb1_id],
                    "callback_config": {
                        **a1_data["draft"]["callback_config"],
                        "callback_delay_seconds": 30,
                        "lead_sources": ["website_form", "api"],
                    },
                }
                upd = await client.put(
                    f"/api/v1/organizations/{org_id}/agents/{a1_data['id']}",
                    headers=owner,
                    json={"revision": a1_data["revision"], "draft": updated_draft},
                )
                assert upd.status_code == 200
                pub = await client.post(
                    f"/api/v1/organizations/{org_id}/agents/{a1_data['id']}/publish",
                    headers=owner,
                    json={"revision": upd.json()["revision"]},
                )
                assert pub.status_code == 200
                assert pub.json()["version_number"] == 1

                # 3. Public website enquiry ingestion -> contact, lead, blocked task
                pub_enq = await client.post(
                    f"/api/v1/public/organizations/{org_id}/enquiries",
                    json={
                        "event_id": "web-evt-1001",
                        "source": "website_form",
                        "display_name": "Kiran Patel",
                        "email": "kiran@example.com",
                        "phone_number": "+919876543210",
                        "notes": "Interested in 2BHK",
                    },
                )
                assert pub_enq.status_code == 201
                assert pub_enq.json()["duplicate"] is False
                assert pub_enq.json()["lifecycle_status"] == "blocked"

                # Duplicate event_id is idempotent
                dup_enq = await client.post(
                    f"/api/v1/public/organizations/{org_id}/enquiries",
                    json={
                        "event_id": "web-evt-1001",
                        "source": "website_form",
                        "display_name": "Kiran Patel",
                        "email": "kiran@example.com",
                        "phone_number": "+919876543210",
                        "notes": "Interested in 2BHK",
                    },
                )
                assert dup_enq.status_code == 201
                assert dup_enq.json()["duplicate"] is True

                # Authenticated enquiry reuses contact & creates 2nd lead
                auth_enq = await client.post(
                    f"/api/v1/organizations/{org_id}/callbacks/enquiries",
                    headers=owner,
                    json={
                        "event_id": "api-evt-1002",
                        "source": "api",
                        "display_name": "Kiran Patel",
                        "email": "kiran@example.com",
                        "notes": "Follow up on pricing",
                        "agent_id": a1_data["id"],
                    },
                )
                assert auth_enq.status_code == 201
                assert (
                    auth_enq.json()["contact_id"]
                    == (
                        await client.get(
                            f"/api/v1/organizations/{org_id}/contacts",
                            headers=owner,
                        )
                    ).json()["items"][0]["id"]
                )

                # Dashboard shows actual counts (2 enquiries, 2 waiting, 0 contacted)
                dash = await client.get(
                    f"/api/v1/organizations/{org_id}/callbacks/dashboard",
                    headers=owner,
                )
                assert dash.status_code == 200
                counts = dash.json()["counts"]
                assert dash.json()["telephony_connected"] is False
                assert counts["enquiries_received"] == 2
                assert counts["waiting_for_connection"] == 2
                assert counts["customers_contacted"] == 0
    finally:
        cleanup_client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        await cleanup_client.drop_database(db_name)
        await cleanup_client.close()
