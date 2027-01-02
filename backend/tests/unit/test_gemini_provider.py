"""Unit tests for Google Gemini provider, settings validation, and factory."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.ai.provider import (
    GeminiProvider,
    LLMProviderError,
    MockLLMProvider,
    OpenAIProvider,
    build_llm_provider,
)
from app.ai.schemas import StructuredOutcome
from app.ai.tools import OPENAI_TOOL_DEFINITIONS
from app.config import Settings


def _base_settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,
        environment="testing",
        mongodb_enabled=False,
        auth_jwt_secret="j" * 40,
        auth_otp_secret="o" * 40,
        auth_delivery_encryption_key=Fernet.generate_key().decode(),
        **overrides,
    )


def test_settings_validates_only_selected_provider_credentials() -> None:
    with pytest.raises(ValidationError):
        _base_settings(
            ai_runtime_enabled=True,
            ai_llm_provider="gemini",
            ai_llm_model="gemini-2.5-flash",
            gemini_api_key=None,
        )

    with pytest.raises(ValidationError):
        _base_settings(
            ai_runtime_enabled=True,
            ai_llm_provider="gemini",
            ai_llm_model="",
            gemini_api_key="AIza-test-key-1234567890",
        )

    gemini_only = _base_settings(
        ai_runtime_enabled=True,
        ai_llm_provider="gemini",
        ai_llm_model="gemini-2.5-flash",
        gemini_api_key="AIza-test-key-1234567890",
        openai_api_key=None,
    )
    assert gemini_only.ai_llm_provider == "gemini"
    assert gemini_only.openai_api_key is None

    openai_only = _base_settings(
        ai_runtime_enabled=True,
        ai_llm_provider="openai",
        ai_llm_model="gpt-4o",
        openai_api_key="sk-test-openai-key",
        gemini_api_key=None,
    )
    assert openai_only.ai_llm_provider == "openai"
    assert openai_only.gemini_api_key is None


@pytest.mark.asyncio
async def test_build_llm_provider_factory() -> None:
    assert build_llm_provider(_base_settings(ai_runtime_enabled=False)) is None

    p_mock = build_llm_provider(
        _base_settings(
            ai_runtime_enabled=True,
            ai_llm_provider="mock",
            ai_llm_model="mock-model",
        )
    )
    assert isinstance(p_mock, MockLLMProvider)
    assert p_mock is not None
    await p_mock.close()

    p_openai = build_llm_provider(
        _base_settings(
            ai_runtime_enabled=True,
            ai_llm_provider="openai",
            ai_llm_model="gpt-4o",
            openai_api_key="sk-test-openai",
        )
    )
    assert isinstance(p_openai, OpenAIProvider)
    await p_openai.close()

    p_gemini = build_llm_provider(
        _base_settings(
            ai_runtime_enabled=True,
            ai_llm_provider="gemini",
            ai_llm_model="gemini-2.5-flash",
            gemini_api_key="AIza-test-gemini",
        )
    )
    assert isinstance(p_gemini, GeminiProvider)
    await p_gemini.close()


@pytest.mark.asyncio
async def test_gemini_provider_contracts_tools_multilingual_and_retries() -> None:
    secret_key = "AIzaSyTestSecretKeyValue1234567890"
    captured_bodies: list[dict[str, Any]] = []
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        assert request.headers["x-goog-api-key"] == secret_key
        assert secret_key not in str(request.url)
        assert (
            str(request.url)
            == "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-2.5-flash:generateContent"
        )
        body = json.loads(request.content.decode())
        captured_bodies.append(body)

        # Simulate transient 429 on first attempt to verify bounded retry
        if call_count == 1:
            return httpx.Response(429, json={"error": {"message": "Rate limited"}})

        # Second attempt returns a functionCall
        if call_count == 2:
            return httpx.Response(
                200,
                json={
                    "usageMetadata": {
                        "promptTokenCount": 90,
                        "candidatesTokenCount": 20,
                        "totalTokenCount": 110,
                    },
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "search_business_knowledge",
                                            "args": {"query": "Hyderabad pricing"},
                                        }
                                    }
                                ],
                            }
                        }
                    ],
                },
            )

        # Third call (after tool result) returns multilingual structured JSON
        return httpx.Response(
            200,
            json={
                "usageMetadata": {
                    "promptTokenCount": 140,
                    "candidatesTokenCount": 45,
                    "totalTokenCount": 185,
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
                                                "హైదరాబాద్ షోరూమ్ ప్లాన్లు "
                                                "INR 5,000 నుండి ప్రారంభమవుతాయి."
                                            ),
                                            "outcome": StructuredOutcome(
                                                interest_classification="interested",
                                                preferred_location="Hyderabad",
                                                conversation_summary=(
                                                    "Shared pricing in Telugu."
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

    provider = GeminiProvider(
        api_key=secret_key,
        model="gemini-2.5-flash",
        timeout_seconds=10.0,
        max_retries=1,
        transport=httpx.MockTransport(handler),
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "Follow platform safety rules."},
        {"role": "user", "content": "హైదరాబాద్ ధర ఎంత?"},
    ]
    first = await provider.generate(
        messages=messages,
        tools=OPENAI_TOOL_DEFINITIONS,
        max_output_tokens=300,
    )
    assert len(first.tool_calls) == 1
    assert first.tool_calls[0].name == "search_business_knowledge"
    assert first.tool_calls[0].arguments == {"query": "Hyderabad pricing"}
    assert first.provider == "gemini"
    assert first.usage.total_tokens == 110

    # Verify request payload shape
    req0 = captured_bodies[0]
    assert req0["systemInstruction"]["parts"][0]["text"] == (
        "Follow platform safety rules."
    )
    assert req0["generationConfig"]["responseMimeType"] == "application/json"
    assert req0["generationConfig"]["maxOutputTokens"] == 300
    assert "responseJsonSchema" in req0["generationConfig"]
    assert len(req0["tools"][0]["functionDeclarations"]) == len(OPENAI_TOOL_DEFINITIONS)

    # Append assistant tool call + tool result and invoke second round
    messages.append(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": first.tool_calls[0].call_id,
                    "type": "function",
                    "function": {
                        "name": first.tool_calls[0].name,
                        "arguments": json.dumps(first.tool_calls[0].arguments),
                    },
                }
            ],
        }
    )
    messages.append(
        {
            "role": "tool",
            "tool_call_id": first.tool_calls[0].call_id,
            "content": json.dumps({"hits": [{"price": "INR 5000"}]}),
        }
    )

    second = await provider.generate(
        messages=messages,
        tools=OPENAI_TOOL_DEFINITIONS,
        max_output_tokens=300,
    )
    assert "INR 5,000" in second.reply
    assert second.outcome.interest_classification == "interested"
    assert second.outcome.preferred_location == "Hyderabad"
    assert second.usage.total_tokens == 185
    # Verify functionResponse part was sent with matching function name
    req_last = captured_bodies[-1]
    last_parts = req_last["contents"][-1]["parts"]
    assert last_parts[0]["functionResponse"]["name"] == "search_business_knowledge"
    await provider.close()


@pytest.mark.asyncio
async def test_gemini_provider_sanitizes_auth_and_error_responses() -> None:
    secret_key = "AIzaSyDoNotLeakThisSecretValue9999"

    def err_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403, json={"error": {"message": f"Denied for {secret_key}"}}
        )

    provider = GeminiProvider(
        api_key=secret_key,
        model="gemini-2.5-flash",
        max_retries=0,
        transport=httpx.MockTransport(err_handler),
    )
    with pytest.raises(LLMProviderError) as exc_info:
        await provider.generate(
            messages=[{"role": "user", "content": "hi"}],
            tools=[],
            max_output_tokens=100,
        )
    assert secret_key not in str(exc_info.value)
    assert "authentication failed" in str(exc_info.value).lower()
    await provider.close()
