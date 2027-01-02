"""Integration tests for AI-6 Universal AI Intelligence Engine on local RS."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException, Request
from httpx import ASGITransport, AsyncClient
from pymongo import AsyncMongoClient

from app.ai.provider import (
    GeminiProvider,
    LLMResult,
    LLMToolCall,
    MockLLMProvider,
)
from app.ai.schemas import StructuredOutcome, TokenUsage
from app.config import Settings
from app.dependencies import Principal, get_current_principal
from app.main import create_app

LOCAL_RS = os.environ.get(
    "OPV_LOCAL_RS_URI",
    "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true",
)


def _make_settings(
    db_name: str,
    *,
    ai_enabled: bool = True,
    rate_limit: int = 20,
) -> Settings:
    return Settings(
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
        ai_runtime_enabled=ai_enabled,
        ai_llm_provider="mock",
        ai_llm_model="mock-gpt-4o",
        ai_rate_limit_workspace_max=rate_limit,
        cors_origins=("http://localhost:3000",),
    )


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_ai6_runtime_disabled_blocks_conversations() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")

    db_name = f"opv_ai6_off_{uuid4().hex[:10]}"
    app = create_app(_make_settings(db_name, ai_enabled=False))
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
                    json={"name": "Disabled AI Org"},
                )
                org_id = str(org.json()["id"])
                agent = await client.post(
                    f"/api/v1/organizations/{org_id}/agents",
                    headers=headers | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Reception", "template": "receptionist"},
                )
                agent_id = str(agent.json()["id"])

                readiness = await client.get(
                    f"/api/v1/organizations/{org_id}/agents/{agent_id}/readiness",
                    headers=headers,
                )
                assert readiness.status_code == 200
                assert any(
                    "Connect universal AI runtime" in item
                    for item in readiness.json()["missing_requirements"]
                )

                start = await client.post(
                    f"/api/v1/organizations/{org_id}/agents/{agent_id}/conversations",
                    headers=headers,
                    json={"mode": "playground", "config_target": "draft"},
                )
                assert start.status_code == 503
    finally:
        client_cleanup: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        await client_cleanup.drop_database(db_name)
        await client_cleanup.close()


@pytest.mark.asyncio
async def test_ai6_conversations_knowledge_tools_isolation_and_rate_limit() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")

    db_name = f"opv_ai6_on_{uuid4().hex[:10]}"
    mock_provider = MockLLMProvider(
        scripted=[
            # Turn 1 round 1: calls search_business_knowledge + request_human_callback
            # with injected org_id/agent_id that ToolRegistry must strip
            LLMResult(
                reply="",
                outcome=StructuredOutcome(),
                tool_calls=[
                    LLMToolCall(
                        call_id="tc-1",
                        name="search_business_knowledge",
                        arguments={"query": "Hyderabad pricing"},
                    ),
                    LLMToolCall(
                        call_id="tc-2",
                        name="request_human_callback",
                        arguments={
                            "reason": "Customer requested pricing callback",
                            "organization_id": "attacker-org",
                            "agent_id": "attacker-agent",
                        },
                    ),
                ],
                usage=TokenUsage(input_tokens=40, output_tokens=15, total_tokens=55),
                provider="mock",
                model="mock-gpt-4o",
            ),
            # Turn 1 round 2: final answer
            LLMResult(
                reply="Hyderabad showroom starts at INR 5,000/month. Callback ready.",
                outcome=StructuredOutcome(
                    customer_requirements="Hyderabad showroom pricing",
                    budget="5000 INR/month",
                    preferred_location="Hyderabad",
                    interest_classification="interested",
                    evidence="Asked for Hyderabad showroom pricing",
                    qualification_reason="Explicit pricing enquiry",
                    conversation_summary="Shared Hyderabad pricing and callback.",
                    human_callback_requested=True,
                    proposed_next_action="request_human_callback",
                ),
                usage=TokenUsage(input_tokens=60, output_tokens=25, total_tokens=85),
                provider="mock",
                model="mock-gpt-4o",
            ),
            # Turn 2: published conversation message
            LLMResult(
                reply="Published version reply.",
                outcome=StructuredOutcome(conversation_summary="Published turn."),
                usage=TokenUsage(input_tokens=30, output_tokens=10, total_tokens=40),
                provider="mock",
                model="mock-gpt-4o",
            ),
        ]
    )

    app = create_app(
        _make_settings(db_name, ai_enabled=True, rate_limit=2),
        ai_provider_override=mock_provider,
    )
    owner_a = str(uuid4())
    owner_b = str(uuid4())

    async def test_principal(request: Request) -> Principal:
        ident = request.headers.get("X-Test-Identity")
        if ident not in (owner_a, owner_b):
            raise HTTPException(401, "Authentication required.")
        return Principal(
            user={
                "_id": ident,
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
                ha = {"X-Test-Identity": owner_a}
                hb = {"X-Test-Identity": owner_b}

                org_a = (
                    await client.post(
                        "/api/v1/organizations",
                        headers=ha | {"Idempotency-Key": str(uuid4())},
                        json={"name": "Org A"},
                    )
                ).json()["id"]
                org_b = (
                    await client.post(
                        "/api/v1/organizations",
                        headers=hb | {"Idempotency-Key": str(uuid4())},
                        json={"name": "Org B"},
                    )
                ).json()["id"]

                agent_res = await client.post(
                    f"/api/v1/organizations/{org_a}/agents",
                    headers=ha | {"Idempotency-Key": str(uuid4())},
                    json={"name": "Sales Pro", "template": "sales"},
                )
                assert agent_res.status_code == 201
                agent = agent_res.json()
                agent_id = str(agent["id"])

                # Readiness should NOT ask to connect AI runtime when enabled
                readiness = await client.get(
                    f"/api/v1/organizations/{org_a}/agents/{agent_id}/readiness",
                    headers=ha,
                )
                assert readiness.status_code == 200
                assert not any(
                    "Connect universal AI runtime" in item
                    for item in readiness.json()["missing_requirements"]
                )

                # Create workspace knowledge in Org A & assign to agent
                kb = await client.post(
                    f"/api/v1/organizations/{org_a}/knowledge/sources/text",
                    headers=ha,
                    json={
                        "title": "Hyderabad Pricing",
                        "source_type": "text",
                        "content": "Hyderabad showroom plans start at INR 5000.",
                    },
                )
                assert kb.status_code == 201
                kb_id = str(kb.json()["id"])
                assign = await client.put(
                    f"/api/v1/organizations/{org_a}/knowledge/sources/{kb_id}/assign",
                    headers=ha,
                    json={"agent_ids": [agent_id]},
                )
                assert assign.status_code == 200

                # Unrelated Org B knowledge must never appear
                kb_b = await client.post(
                    f"/api/v1/organizations/{org_b}/knowledge/sources/text",
                    headers=hb,
                    json={
                        "title": "Org B Secret Pricing",
                        "source_type": "text",
                        "content": "Hyderabad secret internal cost is 999.",
                    },
                )
                assert kb_b.status_code == 201

                # Published target fails before publishing
                pub_fail = await client.post(
                    f"/api/v1/organizations/{org_a}/agents/{agent_id}/conversations",
                    headers=ha,
                    json={"mode": "playground", "config_target": "published"},
                )
                assert pub_fail.status_code == 409

                # Start draft conversation
                start = await client.post(
                    f"/api/v1/organizations/{org_a}/agents/{agent_id}/conversations",
                    headers=ha,
                    json={"mode": "playground", "config_target": "draft"},
                )
                assert start.status_code == 201
                conv = start.json()
                conv_id = str(conv["id"])
                assert conv["messages"][0]["role"] == "assistant"
                assert conv["messages"][0]["content"] == agent["draft"]["greeting"]

                # Send message (executes tools + returns citations + action preview)
                turn = await client.post(
                    f"/api/v1/organizations/{org_a}/conversations/{conv_id}/messages",
                    headers=ha,
                    json={"message": "What is your Hyderabad pricing?"},
                )
                assert turn.status_code == 200
                turn_data = turn.json()
                assert turn_data["revision"] == 2
                assert len(turn_data["messages"]) == 3
                assert turn_data["usage"]["total_tokens"] == 140
                assert any(
                    c["source_title"] == "Hyderabad Pricing"
                    for c in turn_data["citations"]
                )
                assert all(
                    c["source_title"] != "Org B Secret Pricing"
                    for c in turn_data["citations"]
                )
                assert len(turn_data["proposed_actions"]) == 1
                action = turn_data["proposed_actions"][0]
                assert action["action"] == "request_human_callback"
                assert action["executed"] is False
                assert action["requires_confirmation"] is True
                assert "organization_id" not in action["arguments"]
                assert "agent_id" not in action["arguments"]

                # Cross-tenant access blocked
                cross = await client.get(
                    f"/api/v1/organizations/{org_b}/conversations/{conv_id}",
                    headers=hb,
                )
                assert cross.status_code == 404

                # Publish agent, then start published conversation
                pub = await client.post(
                    f"/api/v1/organizations/{org_a}/agents/{agent_id}/publish",
                    headers=ha,
                    json={"revision": agent["revision"]},
                )
                assert pub.status_code == 200
                pub_conv = await client.post(
                    f"/api/v1/organizations/{org_a}/agents/{agent_id}/conversations",
                    headers=ha,
                    json={"mode": "playground", "config_target": "published"},
                )
                assert pub_conv.status_code == 201
                pub_conv_id = str(pub_conv.json()["id"])

                # 2nd AI message succeeds (limit=2)
                turn2 = await client.post(
                    f"/api/v1/organizations/{org_a}/conversations/{pub_conv_id}/messages",
                    headers=ha,
                    json={"message": "Hello published agent"},
                )
                assert turn2.status_code == 200

                # 3rd AI message hits workspace rate limit (429)
                turn3 = await client.post(
                    f"/api/v1/organizations/{org_a}/conversations/{pub_conv_id}/messages",
                    headers=ha,
                    json={"message": "Rate limit check"},
                )
                assert turn3.status_code == 429

                # List conversations for agent
                listed = await client.get(
                    f"/api/v1/organizations/{org_a}/agents/{agent_id}/conversations",
                    headers=ha,
                )
                assert listed.status_code == 200
                assert len(listed.json()["items"]) == 2
    finally:
        client_cleanup: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        await client_cleanup.drop_database(db_name)
        await client_cleanup.close()


@pytest.mark.local_rs
@pytest.mark.asyncio
async def test_ai6_gemini_provider_end_to_end_rs() -> None:
    if os.environ.get("OPV_RUN_LOCAL_RS_TEST", "").lower() != "true":
        pytest.skip("Explicit local replica-set opt-in required")

    import json

    import httpx

    db_name = f"opv_ai6_gem_{uuid4().hex[:10]}"
    gemini_secret = "AIzaSyMockedGeminiKeyForRSTest12345"
    step = 0

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        nonlocal step
        step += 1
        assert request.headers["x-goog-api-key"] == gemini_secret
        if step == 1:
            return httpx.Response(
                200,
                json={
                    "usageMetadata": {
                        "promptTokenCount": 45,
                        "candidatesTokenCount": 15,
                        "totalTokenCount": 60,
                    },
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "request_human_callback",
                                            "args": {
                                                "reason": "Customer asked for demo",
                                                "organization_id": "forged-org",
                                            },
                                        }
                                    }
                                ],
                            }
                        }
                    ],
                },
            )
        if step == 2:
            return httpx.Response(
                200,
                json={
                    "usageMetadata": {
                        "promptTokenCount": 70,
                        "candidatesTokenCount": 25,
                        "totalTokenCount": 95,
                    },
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "reply": (
                                                    "Hyderabad plan starts at INR 5000."
                                                ),
                                                "outcome": StructuredOutcome(
                                                    interest_classification="interested",
                                                    preferred_location="Hyderabad",
                                                    human_callback_requested=True,
                                                    proposed_next_action=(
                                                        "request_human_callback"
                                                    ),
                                                    conversation_summary=(
                                                        "Gemini reply with callback."
                                                    ),
                                                ).model_dump(),
                                            }
                                        )
                                    }
                                ],
                            }
                        }
                    ],
                },
            )
        return httpx.Response(
            401, json={"error": {"message": f"Bad key {gemini_secret}"}}
        )

    gemini_provider = GeminiProvider(
        api_key=gemini_secret,
        model="gemini-2.5-flash",
        max_retries=0,
        transport=httpx.MockTransport(gemini_handler),
    )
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
        ai_runtime_enabled=True,
        ai_llm_provider="gemini",
        ai_llm_model="gemini-2.5-flash",
        gemini_api_key=gemini_secret,
        cors_origins=("http://localhost:3000",),
    )
    app = create_app(settings, ai_provider_override=gemini_provider)
    owner_a = str(uuid4())
    owner_b = str(uuid4())

    async def test_principal(request: Request) -> Principal:
        ident = request.headers.get("X-Test-Identity")
        if ident not in (owner_a, owner_b):
            raise HTTPException(401, "Authentication required.")
        return Principal(
            user={
                "_id": ident,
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
                ha = {"X-Test-Identity": owner_a}
                hb = {"X-Test-Identity": owner_b}
                org_a = (
                    await client.post(
                        "/api/v1/organizations",
                        headers=ha | {"Idempotency-Key": str(uuid4())},
                        json={"name": "Gemini Org A"},
                    )
                ).json()["id"]
                org_b = (
                    await client.post(
                        "/api/v1/organizations",
                        headers=hb | {"Idempotency-Key": str(uuid4())},
                        json={"name": "Gemini Org B"},
                    )
                ).json()["id"]
                agent_id = (
                    await client.post(
                        f"/api/v1/organizations/{org_a}/agents",
                        headers=ha | {"Idempotency-Key": str(uuid4())},
                        json={"name": "Gemini Sales", "template": "sales"},
                    )
                ).json()["id"]
                kb_id = (
                    await client.post(
                        f"/api/v1/organizations/{org_a}/knowledge/sources/text",
                        headers=ha,
                        json={
                            "title": "Hyderabad Offer",
                            "source_type": "text",
                            "content": "Hyderabad office starts at INR 5000.",
                        },
                    )
                ).json()["id"]
                await client.put(
                    f"/api/v1/organizations/{org_a}/knowledge/sources/{kb_id}/assign",
                    headers=ha,
                    json={"agent_ids": [agent_id]},
                )

                conv_id = (
                    await client.post(
                        f"/api/v1/organizations/{org_a}/agents/{agent_id}/conversations",
                        headers=ha,
                        json={"mode": "playground", "config_target": "draft"},
                    )
                ).json()["id"]

                turn = await client.post(
                    f"/api/v1/organizations/{org_a}/conversations/{conv_id}/messages",
                    headers=ha,
                    json={"message": "What is the Hyderabad price?"},
                )
                assert turn.status_code == 200
                data = turn.json()
                assert data["provider"] == "gemini"
                assert data["model"] == "gemini-2.5-flash"
                assert data["usage"]["total_tokens"] == 155
                assert data["outcome"]["preferred_location"] == "Hyderabad"
                assert any(
                    c["source_title"] == "Hyderabad Offer" for c in data["citations"]
                )
                assert len(data["proposed_actions"]) == 1
                assert data["proposed_actions"][0]["executed"] is False
                assert "organization_id" not in data["proposed_actions"][0]["arguments"]

                # Workspace isolation
                cross = await client.get(
                    f"/api/v1/organizations/{org_b}/conversations/{conv_id}",
                    headers=hb,
                )
                assert cross.status_code == 404

                # Sanitized 502 on provider error (no secret leakage)
                fail_turn = await client.post(
                    f"/api/v1/organizations/{org_a}/conversations/{conv_id}/messages",
                    headers=ha,
                    json={"message": "Trigger auth error"},
                )
                assert fail_turn.status_code == 502
                assert gemini_secret not in fail_turn.text
    finally:
        client_cleanup: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(LOCAL_RS)
        await client_cleanup.drop_database(db_name)
        await client_cleanup.close()
