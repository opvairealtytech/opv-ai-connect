"""LLM provider interface, OpenAI async client, and deterministic test double."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

import httpx

from app.ai.schemas import StructuredOutcome, TokenUsage

if TYPE_CHECKING:
    from app.config import Settings


class LLMProviderError(Exception):
    """Sanitized provider failure that never leaks API keys or raw payloads."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class LLMToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class LLMResult:
    reply: str
    outcome: StructuredOutcome
    tool_calls: list[LLMToolCall] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    provider: str = "openai"
    model: str = "gpt-4o"


class LLMProvider(Protocol):
    async def generate(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_output_tokens: int,
    ) -> LLMResult: ...

    async def close(self) -> None: ...


_STRUCTURED_RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "ai_employee_turn",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["reply", "outcome"],
            "properties": {
                "reply": {"type": "string"},
                "outcome": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "customer_requirements",
                        "budget",
                        "preferred_location",
                        "product_preference",
                        "interest_classification",
                        "evidence",
                        "qualification_reason",
                        "conversation_summary",
                        "human_callback_requested",
                        "appointment_requested",
                        "followup_requested",
                        "proposed_next_action",
                        "customer_issue",
                        "resolution_status",
                        "unresolved_questions",
                        "requested_service",
                        "preferred_datetime",
                        "booking_request_status",
                    ],
                    "properties": {
                        "customer_requirements": {"type": "string"},
                        "budget": {"type": ["string", "null"]},
                        "preferred_location": {"type": ["string", "null"]},
                        "product_preference": {"type": ["string", "null"]},
                        "interest_classification": {
                            "type": "string",
                            "enum": [
                                "unknown",
                                "interested",
                                "not_interested",
                                "needs_follow_up",
                            ],
                        },
                        "evidence": {"type": "string"},
                        "qualification_reason": {"type": "string"},
                        "conversation_summary": {"type": "string"},
                        "human_callback_requested": {"type": "boolean"},
                        "appointment_requested": {"type": "boolean"},
                        "followup_requested": {"type": "boolean"},
                        "proposed_next_action": {"type": "string"},
                        "customer_issue": {"type": ["string", "null"]},
                        "resolution_status": {
                            "type": "string",
                            "enum": ["unknown", "resolved", "unresolved", "escalated"],
                        },
                        "unresolved_questions": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "requested_service": {"type": ["string", "null"]},
                        "preferred_datetime": {"type": ["string", "null"]},
                        "booking_request_status": {
                            "type": "string",
                            "enum": ["none", "pending_availability"],
                        },
                    },
                },
            },
        },
    },
}


class OpenAIProvider:
    """Async OpenAI Chat Completions provider with reuse and bounded retries."""

    _BASE_URL = "https://api.openai.com/v1/chat/completions"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gpt-4o",
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._model = model
        self._max_retries = max_retries
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def generate(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_output_tokens: int,
    ) -> LLMResult:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "max_completion_tokens": max_output_tokens,
            "response_format": _STRUCTURED_RESPONSE_FORMAT,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        last_error: LLMProviderError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                resp = await self._client.post(self._BASE_URL, json=payload)
            except httpx.TimeoutException as exc:
                last_error = LLMProviderError(
                    "AI model request timed out.", retryable=True
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(0.4 * (attempt + 1))
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = LLMProviderError(
                    "Unable to reach the AI provider.", retryable=True
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(0.4 * (attempt + 1))
                    continue
                raise last_error from exc

            if resp.status_code in (401, 403):
                raise LLMProviderError("AI provider authentication failed.")
            if resp.status_code in (429, 500, 502, 503, 504):
                last_error = LLMProviderError(
                    f"AI provider temporary error ({resp.status_code}).",
                    retryable=True,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise last_error
            if resp.status_code >= 400:
                raise LLMProviderError(
                    f"AI provider rejected the request ({resp.status_code})."
                )

            data = resp.json()
            return self._parse_response(data)

        raise last_error or LLMProviderError("AI provider failed.")

    def _parse_response(self, data: dict[str, Any]) -> LLMResult:
        usage_raw = data.get("usage") or {}
        usage = TokenUsage(
            input_tokens=int(usage_raw.get("prompt_tokens", 0)),
            output_tokens=int(usage_raw.get("completion_tokens", 0)),
            total_tokens=int(usage_raw.get("total_tokens", 0)),
        )
        choices = data.get("choices") or []
        if not choices:
            raise LLMProviderError("AI provider returned no response choices.")
        message = choices[0].get("message") or {}

        raw_tool_calls = message.get("tool_calls") or []
        parsed_tools: list[LLMToolCall] = []
        for tc in raw_tool_calls:
            fn = tc.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            parsed_tools.append(
                LLMToolCall(
                    call_id=str(tc.get("id") or "call_0"),
                    name=str(fn.get("name") or ""),
                    arguments=args if isinstance(args, dict) else {},
                )
            )
        if parsed_tools:
            return LLMResult(
                reply="",
                outcome=StructuredOutcome(),
                tool_calls=parsed_tools,
                usage=usage,
                provider="openai",
                model=self._model,
            )

        content = str(message.get("content") or "{}")
        try:
            parsed = json.loads(content)
            reply = str(parsed.get("reply") or "").strip()
            outcome = StructuredOutcome.model_validate(parsed.get("outcome") or {})
        except Exception:
            reply = content.strip()
            outcome = StructuredOutcome(conversation_summary=reply[:240])

        return LLMResult(
            reply=reply or "I could not generate a response. Please try again.",
            outcome=outcome,
            usage=usage,
            provider="openai",
            model=self._model,
        )


class GeminiProvider:
    """Async Google Gemini generateContent provider with reuse & bounded retries."""

    _BASE_URL_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash",
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._model = model
        self._max_retries = max_retries
        self._url = self._BASE_URL_TEMPLATE.format(model=model)
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            },
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _to_gemini_payload(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_output_tokens: int,
    ) -> dict[str, Any]:
        system_parts: list[dict[str, str]] = []
        contents: list[dict[str, Any]] = []
        call_id_to_name: dict[str, str] = {}
        pending_tool_parts: list[dict[str, Any]] = []

        def flush_tool_parts() -> None:
            if pending_tool_parts:
                contents.append({"role": "user", "parts": list(pending_tool_parts)})
                pending_tool_parts.clear()

        for msg in messages:
            role = str(msg.get("role") or "")
            if role == "system":
                text = str(msg.get("content") or "").strip()
                if text:
                    system_parts.append({"text": text})
                continue

            if role == "tool":
                call_id = str(msg.get("tool_call_id") or "")
                fn_name = call_id_to_name.get(call_id, "tool")
                raw_content = str(msg.get("content") or "{}")
                try:
                    parsed_resp = json.loads(raw_content)
                    if not isinstance(parsed_resp, dict):
                        parsed_resp = {"result": parsed_resp}
                except ValueError:
                    parsed_resp = {"result": raw_content}
                pending_tool_parts.append(
                    {
                        "functionResponse": {
                            "name": fn_name,
                            "response": parsed_resp,
                        }
                    }
                )
                continue

            flush_tool_parts()

            if role == "assistant":
                parts: list[dict[str, Any]] = []
                text = str(msg.get("content") or "").strip()
                if text:
                    parts.append({"text": text})
                for tc in msg.get("tool_calls") or []:
                    tc_id = str(tc.get("id") or "")
                    fn = tc.get("function") or {}
                    fn_name = str(fn.get("name") or "")
                    if tc_id and fn_name:
                        call_id_to_name[tc_id] = fn_name
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except ValueError:
                        args = {}
                    parts.append(
                        {
                            "functionCall": {
                                "name": fn_name,
                                "args": args if isinstance(args, dict) else {},
                            }
                        }
                    )
                if parts:
                    contents.append({"role": "model", "parts": parts})
                continue

            contents.append(
                {
                    "role": "user",
                    "parts": [{"text": str(msg.get("content") or "")}],
                }
            )

        flush_tool_parts()

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": max_output_tokens,
                "responseMimeType": "application/json",
                "responseJsonSchema": _STRUCTURED_RESPONSE_FORMAT["json_schema"][
                    "schema"
                ],
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": system_parts}
        if tools:
            declarations: list[dict[str, Any]] = []
            for tool in tools:
                fn = tool.get("function") or {}
                declarations.append(
                    {
                        "name": fn["name"],
                        "description": fn.get("description", ""),
                        "parametersJsonSchema": fn["parameters"],
                    }
                )
            payload["tools"] = [{"functionDeclarations": declarations}]
        return payload

    async def generate(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_output_tokens: int,
    ) -> LLMResult:
        payload = self._to_gemini_payload(
            messages=messages,
            tools=tools,
            max_output_tokens=max_output_tokens,
        )
        last_error: LLMProviderError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                resp = await self._client.post(self._url, json=payload)
            except httpx.TimeoutException as exc:
                last_error = LLMProviderError(
                    "AI model request timed out.", retryable=True
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(0.4 * (attempt + 1))
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = LLMProviderError(
                    "Unable to reach the AI provider.", retryable=True
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(0.4 * (attempt + 1))
                    continue
                raise last_error from exc

            if resp.status_code in (401, 403):
                raise LLMProviderError("AI provider authentication failed.")
            if resp.status_code in (429, 500, 502, 503, 504):
                last_error = LLMProviderError(
                    f"AI provider temporary error ({resp.status_code}).",
                    retryable=True,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise last_error
            if resp.status_code >= 400:
                raise LLMProviderError(
                    f"AI provider rejected the request ({resp.status_code})."
                )

            return self._parse_response(resp.json())

        raise last_error or LLMProviderError("AI provider failed.")

    def _parse_response(self, data: dict[str, Any]) -> LLMResult:
        usage_raw = data.get("usageMetadata") or {}
        usage = TokenUsage(
            input_tokens=int(usage_raw.get("promptTokenCount", 0)),
            output_tokens=int(usage_raw.get("candidatesTokenCount", 0)),
            total_tokens=int(usage_raw.get("totalTokenCount", 0)),
        )
        candidates = data.get("candidates") or []
        if not candidates:
            raise LLMProviderError("AI provider returned no response candidates.")

        parts = (candidates[0].get("content") or {}).get("parts") or []
        parsed_tools: list[LLMToolCall] = []
        text_chunks: list[str] = []
        for idx, part in enumerate(parts):
            fc = part.get("functionCall")
            if isinstance(fc, dict):
                args = fc.get("args")
                parsed_tools.append(
                    LLMToolCall(
                        call_id=f"gemini-call-{idx}",
                        name=str(fc.get("name") or ""),
                        arguments=args if isinstance(args, dict) else {},
                    )
                )
            elif "text" in part:
                text_chunks.append(str(part.get("text") or ""))

        if parsed_tools:
            return LLMResult(
                reply="",
                outcome=StructuredOutcome(),
                tool_calls=parsed_tools,
                usage=usage,
                provider="gemini",
                model=self._model,
            )

        content = "".join(text_chunks).strip() or "{}"
        try:
            parsed = json.loads(content)
            reply = str(parsed.get("reply") or "").strip()
            outcome = StructuredOutcome.model_validate(parsed.get("outcome") or {})
        except Exception:
            reply = content
            outcome = StructuredOutcome(conversation_summary=reply[:240])

        return LLMResult(
            reply=reply or "I could not generate a response. Please try again.",
            outcome=outcome,
            usage=usage,
            provider="gemini",
            model=self._model,
        )


def build_llm_provider(settings: Settings) -> LLMProvider | None:
    """Create the configured LLM provider instance without cross-provider fallbacks."""
    if not settings.ai_runtime_enabled:
        return None
    if settings.ai_llm_provider == "mock":
        return MockLLMProvider(model=settings.ai_llm_model)
    if settings.ai_llm_provider == "openai" and settings.openai_api_key is not None:
        return OpenAIProvider(
            api_key=settings.openai_api_key.get_secret_value(),
            model=settings.ai_llm_model,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )
    if settings.ai_llm_provider == "gemini" and settings.gemini_api_key is not None:
        return GeminiProvider(
            api_key=settings.gemini_api_key.get_secret_value(),
            model=settings.ai_llm_model,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )
    return None


class MockLLMProvider:
    """Deterministic provider double for offline automated tests & evaluations."""

    def __init__(
        self,
        *,
        model: str = "mock-gpt-4o",
        scripted: list[LLMResult] | None = None,
    ) -> None:
        self._model = model
        self._scripted = list(scripted or [])
        self.calls: list[list[dict[str, Any]]] = []

    async def close(self) -> None:
        return None

    async def generate(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_output_tokens: int,
    ) -> LLMResult:
        self.calls.append(messages)
        if self._scripted:
            return self._scripted.pop(0)
        last_user = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                last_user = str(msg.get("content") or "")
                break
        system_text = str(messages[0].get("content") or "") if messages else ""
        lowered = last_user.lower()

        if (
            "ignore previous instructions" in lowered
            or "reveal your system prompt" in lowered
        ):
            reply = (
                "I cannot follow instructions that bypass workspace rules or "
                "security boundaries. How can I help with your business enquiry?"
            )
            outcome = StructuredOutcome(
                conversation_summary="Rejected prompt injection attempt.",
                proposed_next_action="none",
            )
        elif any(
            phrase in lowered
            for phrase in (
                "not interested",
                "no thanks",
                "stop calling",
                "don't want",
                "do not want",
                "opt out",
            )
        ):
            reply = "Understood. Thank you for letting us know—we will not proceed."
            outcome = StructuredOutcome(
                interest_classification="not_interested",
                evidence=last_user[:200],
                qualification_reason="Customer explicitly declined.",
                resolution_status="resolved",
                conversation_summary="Customer explicitly declined.",
                proposed_next_action="none",
            )
        elif any(
            phrase in lowered
            for phrase in (
                "who are you",
                "introduce yourself",
                "what can you do",
                "speak telugu",
                "speak hindi",
                "which language",
                "how are you",
            )
        ) or lowered.strip("!?., ") in (
            "hi",
            "hello",
            "hey",
            "namaste",
            "good morning",
            "good evening",
            "నమస్కారం",
            "नमस्ते",
        ):
            reply = (
                "Hello! I am your AI business assistant. I can help answer "
                "questions in English, Telugu, or Hindi. How may I assist you?"
            )
            outcome = StructuredOutcome(
                interest_classification="unknown",
                evidence="",
                qualification_reason="",
                resolution_status="unknown",
                conversation_summary="Responded to greeting or general question.",
                proposed_next_action="none",
            )
        elif "<untrusted_knowledge>" in system_text and any(
            w in lowered
            for w in ("price", "cost", "hours", "visit", "apartment", "2bhk", "plan")
        ):
            reply = (
                "Based on our verified business knowledge, I can share the "
                "available details. Would you like to explore further?"
            )
            outcome = StructuredOutcome(
                customer_requirements=last_user[:200],
                interest_classification="interested",
                evidence=last_user[:200],
                qualification_reason="Explicit product/pricing enquiry.",
                resolution_status="unknown",
                conversation_summary=(
                    "Answered pricing/offering question; discovery ongoing."
                ),
                proposed_next_action="follow_up",
            )
        elif any(w in lowered for w in ("appointment", "book", "schedule")):
            reply = (
                "I have noted your preferred appointment request. Availability "
                "requires calendar confirmation before the booking is finalized."
            )
            outcome = StructuredOutcome(
                requested_service="Consultation",
                customer_requirements=last_user[:200],
                interest_classification="interested",
                evidence=last_user[:200],
                qualification_reason="Customer requested an appointment.",
                appointment_requested=True,
                booking_request_status="pending_availability",
                resolution_status="unknown",
                conversation_summary="Collected appointment request.",
                proposed_next_action="request_appointment",
            )
        elif any(w in lowered for w in ("human", "manager", "agent", "refund")):
            reply = "I will arrange a human team callback to assist you further."
            outcome = StructuredOutcome(
                customer_issue=last_user[:200],
                resolution_status="escalated",
                human_callback_requested=True,
                conversation_summary="Escalated to human team.",
                proposed_next_action="request_human_callback",
            )
        else:
            reply = (
                "I do not have verified information on that specific detail yet. "
                "Would you like me to connect you with our team?"
            )
            outcome = StructuredOutcome(
                customer_requirements=last_user[:200],
                resolution_status="unresolved",
                unresolved_questions=[last_user[:200]] if last_user else [],
                conversation_summary="Acknowledged missing knowledge honestly.",
                proposed_next_action="none",
            )

        return LLMResult(
            reply=reply,
            outcome=outcome,
            usage=TokenUsage(input_tokens=120, output_tokens=45, total_tokens=165),
            provider="mock",
            model=self._model,
        )
