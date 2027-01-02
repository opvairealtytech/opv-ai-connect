"""Local replica-set tests for workspace communication channels and readiness."""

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

LOCAL_RS = os.environ.get(
    "OPV_LOCAL_RS_URI",
    "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true",
)


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_workspace_channel_connections_and_readiness_isolation() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")

    db_name = f"opv_comm_test_{uuid4().hex[:12]}"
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
                    json={"name": "Comm Co"},
                )
                assert org_res.status_code == 201
                org_id = str(org_res.json()["id"])

                # Create WhatsApp & SMS connections without an AI employee
                wa = await client.post(
                    f"/api/v1/organizations/{org_id}/communication/channels",
                    headers=owner,
                    json={
                        "channel_type": "whatsapp",
                        "display_name": "Main WhatsApp",
                        "identifier": "+919876543210",
                        "ownership": "customer_owned",
                        "capabilities": ["whatsapp"],
                    },
                )
                assert wa.status_code == 201
                assert wa.json()["status"] == "pending_verification"

                sms = await client.post(
                    f"/api/v1/organizations/{org_id}/communication/channels",
                    headers=owner,
                    json={
                        "channel_type": "sms",
                        "display_name": "Transactional SMS",
                        "identifier": "OPVCON",
                        "ownership": "platform_managed",
                        "capabilities": ["sms", "otp"],
                    },
                )
                assert sms.status_code == 201

                # Duplicate identifier in same workspace rejected
                dup = await client.post(
                    f"/api/v1/organizations/{org_id}/communication/channels",
                    headers=owner,
                    json={
                        "channel_type": "sms",
                        "display_name": "Duplicate",
                        "identifier": "OPVCON",
                        "ownership": "platform_managed",
                        "capabilities": ["sms"],
                    },
                )
                assert dup.status_code == 409

                # Cross-workspace access denied
                cross = await client.get(
                    f"/api/v1/organizations/{org_id}/communication/channels",
                    headers=other,
                )
                assert cross.status_code == 404

                # Readiness reflects accurate counts & auth OTP isolation
                readiness = await client.get(
                    f"/api/v1/organizations/{org_id}/communication/readiness",
                    headers=owner,
                )
                assert readiness.status_code == 200
                data = readiness.json()
                assert data["auth_otp_isolated"] is True
                assert data["ai_employees_count"] == 0
                by_type = {p["channel_type"]: p for p in data["products"]}
                assert by_type["whatsapp"]["connected_count"] == 0
                assert by_type["whatsapp"]["pending_count"] == 1
                assert by_type["whatsapp"]["live_delivery_available"] is False
                assert by_type["sms"]["pending_count"] == 1
                assert by_type["email"]["pending_count"] == 0
                assert by_type["telephony"]["pending_count"] == 0
    finally:
        cleanup: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        await cleanup.drop_database(db_name)
        await cleanup.close()
