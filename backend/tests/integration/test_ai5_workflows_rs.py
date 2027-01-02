"""Tests for AI-5 specialized agent workflows, readiness, operations, and contracts."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException, Request
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from pymongo import AsyncMongoClient

from app.agents.contracts import AgentActionContract, AgentEventContract
from app.agents.schemas import AgentTemplate
from app.agents.templates import list_templates
from app.config import Settings
from app.dependencies import Principal, get_current_principal
from app.main import create_app

LOCAL_RS = os.environ.get(
    "OPV_LOCAL_RS_URI",
    "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true",
)


def test_agent_event_and_action_contracts() -> None:
    org_id, agent_id, ver_id = uuid4(), uuid4(), uuid4()
    event = AgentEventContract(
        event_id="evt-1001",
        event_type="enquiry.received",
        organization_id=org_id,
        agent_id=agent_id,
        published_version_id=ver_id,
        occurred_at=datetime.now(UTC),
    )
    assert event.event_type == "enquiry.received"

    action = AgentActionContract(
        action="request_appointment",
        organization_id=org_id,
        agent_id=agent_id,
        published_version_id=ver_id,
        idempotency_key="act-1001",
        consent_verified=False,
    )
    assert action.requires_runtime is True

    with pytest.raises(ValidationError):
        AgentActionContract(
            action="arbitrary_shell_exec",
            organization_id=org_id,
            agent_id=agent_id,
            published_version_id=ver_id,
            idempotency_key="act-bad",
        )


def test_all_seven_specialized_templates_have_role_workflows() -> None:
    templates = {t.id: t for t in list_templates()}
    specialized: tuple[AgentTemplate, ...] = (
        "instant_callback",
        "sales",
        "receptionist",
        "customer_support",
        "appointment",
        "followup",
        "website_chatbot",
    )
    for role in specialized:
        tpl = templates[role]
        assert tpl.draft.workflow_config is not None
        assert tpl.draft.workflow_config.business_objective


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_ai5_specialized_workflows_readiness_and_operations() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")

    db_name = f"opv_ai5_test_{uuid4().hex[:12]}"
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
    owner_id = str(uuid4())

    async def test_principal(request: Request) -> Principal:
        if request.headers.get("X-Test-Identity") != owner_id:
            raise HTTPException(401, "Authentication required.")
        return Principal(
            user={
                "_id": owner_id,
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
                headers = {"X-Test-Identity": owner_id}
                org = await client.post(
                    "/api/v1/organizations",
                    headers=headers | {"Idempotency-Key": str(uuid4())},
                    json={"name": "AI5 Corp"},
                )
                assert org.status_code == 201
                org_id = str(org.json()["id"])

                # Create Appointment Assistant and Follow-up Assistant
                appt = await client.post(
                    f"/api/v1/organizations/{org_id}/agents",
                    headers=headers | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Booking AI", "template": "appointment"},
                )
                assert appt.status_code == 201
                appt_data = appt.json()
                assert appt_data["draft"]["workflow_config"]["appointment"] is not None

                # Invalid operating hours rejected
                bad_draft = {
                    **appt_data["draft"],
                    "workflow_config": {
                        **appt_data["draft"]["workflow_config"],
                        "operating_hours_start": "25:99",
                    },
                }
                bad_upd = await client.put(
                    f"/api/v1/organizations/{org_id}/agents/{appt_data['id']}",
                    headers=headers,
                    json={"revision": appt_data["revision"], "draft": bad_draft},
                )
                assert bad_upd.status_code == 422

                # Readiness shows draft -> published_waiting_runtime (never active)
                rd1 = await client.get(
                    f"/api/v1/organizations/{org_id}/agents/{appt_data['id']}/readiness",
                    headers=headers,
                )
                assert rd1.status_code == 200
                assert rd1.json()["lifecycle_state"] == "draft"
                assert rd1.json()["runtime_ready"] is False

                pub = await client.post(
                    f"/api/v1/organizations/{org_id}/agents/{appt_data['id']}/publish",
                    headers=headers,
                    json={"revision": appt_data["revision"]},
                )
                assert pub.status_code == 200

                rd2 = await client.get(
                    f"/api/v1/organizations/{org_id}/agents/{appt_data['id']}/readiness",
                    headers=headers,
                )
                assert rd2.status_code == 200
                assert rd2.json()["configuration_published"] is True
                assert rd2.json()["lifecycle_state"] == "published_waiting_runtime"
                assert rd2.json()["runtime_ready"] is False

                # Operations endpoint returns honest 0 metrics for appointment role
                ops = await client.get(
                    f"/api/v1/organizations/{org_id}/agents/{appt_data['id']}/operations",
                    headers=headers,
                )
                assert ops.status_code == 200
                assert ops.json()["runtime_connected"] is False
                labels = [m["label"] for m in ops.json()["metrics"]]
                assert "Confirmed appointments" in labels
                assert all(m["value"] == 0 for m in ops.json()["metrics"])
    finally:
        cleanup: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        await cleanup.drop_database(db_name)
        await cleanup.close()
