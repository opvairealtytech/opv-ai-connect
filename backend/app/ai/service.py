"""Universal AI Intelligence Engine service."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from app.agents.repository import AgentRepository
from app.agents.schemas import AgentDraft
from app.ai.instructions import assemble_instructions
from app.ai.provider import LLMProvider, LLMProviderError, LLMResult
from app.ai.repository import AIConversationRepository
from app.ai.schemas import (
    CitationRef,
    ConversationList,
    ConversationMessage,
    ConversationMode,
    ConversationResponse,
    ProposedAction,
    SendMessageRequest,
    StartConversationRequest,
    StructuredOutcome,
    TokenUsage,
    normalize_outcome,
)
from app.ai.tools import OPENAI_TOOL_DEFINITIONS, ToolRegistry
from app.auth.repository import AuthRepository
from app.config import Settings
from app.database import MongoDatabase, utc_now
from app.knowledge.repository import KnowledgeRepository
from app.knowledge.schemas import KnowledgeRetrieveRequest
from app.knowledge.service import KnowledgeService
from app.organizations.service import OrganizationContext


def _dedupe_citations(items: list[CitationRef]) -> list[CitationRef]:
    seen: set[tuple[str, int | None, str | None]] = set()
    out: list[CitationRef] = []
    for item in items:
        key = (item.source_id, item.page_number, item.source_url)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _dedupe_actions(items: list[ProposedAction]) -> list[ProposedAction]:
    seen: set[tuple[str, str]] = set()
    out: list[ProposedAction] = []
    for item in items:
        key = (item.action, json.dumps(item.arguments, sort_keys=True))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _to_response(doc: dict[str, Any]) -> ConversationResponse:
    return ConversationResponse(
        id=doc["_id"],
        organization_id=doc["organization_id"],
        agent_id=doc["agent_id"],
        agent_name=doc["agent_name"],
        template=doc["template"],
        mode=doc["mode"],
        config_target=doc["config_target"],
        published_version_id=doc.get("published_version_id"),
        revision=int(doc["revision"]),
        status=doc["status"],
        messages=[ConversationMessage.model_validate(m) for m in doc["messages"]],
        citations=[CitationRef.model_validate(c) for c in doc["citations"]],
        proposed_actions=[
            ProposedAction.model_validate(a) for a in doc["proposed_actions"]
        ],
        outcome=StructuredOutcome.model_validate(doc["outcome"]),
        usage=TokenUsage.model_validate(doc["usage"]),
        provider=doc["provider"],
        model=doc["model"],
        latency_ms=doc.get("latency_ms"),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


class AIIntelligenceService:
    """Shared intelligence orchestrator powering all AI employee templates."""

    def __init__(
        self,
        *,
        settings: Settings,
        database: MongoDatabase,
        provider: LLMProvider | None,
        semaphore: asyncio.Semaphore | None = None,
    ) -> None:
        self.settings = settings
        self.database = database
        self.provider = provider
        self.semaphore = semaphore or asyncio.Semaphore(
            settings.ai_max_concurrent_executions
        )
        self.repo = AIConversationRepository(database.db)
        self.agents = AgentRepository(database.db)
        self.auth_repo = AuthRepository(database.db)
        self.knowledge = KnowledgeService(
            database,
            KnowledgeRepository(database.db),
            self.agents,
        )
        self.tools = ToolRegistry(database)

    def _require_runtime(self) -> LLMProvider:
        if not self.settings.ai_runtime_enabled or self.provider is None:
            raise HTTPException(503, "AI runtime is not enabled.")
        return self.provider

    async def _resolve_agent_draft(
        self,
        context: OrganizationContext,
        agent_id: str,
        config_target: str,
    ) -> tuple[AgentDraft, str | None]:
        agent_doc = await self.agents.get(context, agent_id)
        if agent_doc is None:
            raise HTTPException(404, "AI employee not found.")
        if agent_doc.get("status") == "archived":
            raise HTTPException(409, "Archived AI employees cannot run conversations.")

        if config_target == "published":
            version_id = agent_doc.get("published_version_id")
            if not version_id:
                raise HTTPException(409, "AI employee has no published version yet.")
            version_doc = await self.agents.get_version(context, agent_id, version_id)
            if version_doc is None:
                raise HTTPException(404, "Published AI employee version not found.")
            return AgentDraft.model_validate(version_doc["configuration"]), version_id

        return AgentDraft.model_validate(agent_doc["draft"]), agent_doc.get(
            "published_version_id"
        )

    async def start_conversation(
        self,
        context: OrganizationContext,
        agent_id: str,
        payload: StartConversationRequest,
    ) -> ConversationResponse:
        self._require_runtime()
        draft, version_id = await self._resolve_agent_draft(
            context, agent_id, payload.config_target
        )
        now = utc_now()
        greeting_msg = ConversationMessage(
            role="assistant",
            content=draft.greeting,
            created_at=now,
        )
        doc = {
            "_id": str(uuid4()),
            "agent_id": agent_id,
            "agent_name": draft.name,
            "template": draft.template,
            "mode": payload.mode,
            "config_target": payload.config_target,
            "published_version_id": version_id
            if payload.config_target == "published"
            else None,
            "revision": 1,
            "status": "active",
            "customer_name": payload.customer_name,
            "language_hint": payload.language_hint,
            "messages": [greeting_msg.model_dump()],
            "citations": [],
            "proposed_actions": [],
            "outcome": StructuredOutcome().model_dump(),
            "usage": TokenUsage().model_dump(),
            "provider": self.settings.ai_llm_provider,
            "model": self.settings.ai_llm_model,
            "latency_ms": None,
            "created_at": now,
            "updated_at": now,
        }
        created = await self.repo.create(context, doc)
        return _to_response(created)

    async def list_conversations(
        self,
        context: OrganizationContext,
        agent_id: str,
        *,
        mode: ConversationMode | None = None,
        limit: int = 25,
    ) -> ConversationList:
        agent_doc = await self.agents.get(context, agent_id)
        if agent_doc is None:
            raise HTTPException(404, "AI employee not found.")
        rows = await self.repo.list_for_agent(context, agent_id, mode=mode, limit=limit)
        return ConversationList(items=[_to_response(r) for r in rows])

    async def get_conversation(
        self,
        context: OrganizationContext,
        conversation_id: str,
    ) -> ConversationResponse:
        doc = await self.repo.get(context, conversation_id)
        if doc is None:
            raise HTTPException(404, "Conversation not found.")
        return _to_response(doc)

    async def send_message(
        self,
        context: OrganizationContext,
        conversation_id: str,
        payload: SendMessageRequest,
    ) -> ConversationResponse:
        provider = self._require_runtime()
        allowed = await self.auth_repo.increment_rate_limit(
            key=f"ai_conv:{context.organization_id}",
            limit=self.settings.ai_rate_limit_workspace_max,
            window_seconds=self.settings.ai_rate_limit_window_seconds,
        )
        if not allowed:
            raise HTTPException(
                429,
                "Workspace AI rate limit exceeded. Wait before sending more messages.",
            )

        conv = await self.repo.get(context, conversation_id)
        if conv is None:
            raise HTTPException(404, "Conversation not found.")
        if conv["status"] != "active":
            raise HTTPException(409, "Conversation is closed.")

        draft, _ = await self._resolve_agent_draft(
            context, conv["agent_id"], conv["config_target"]
        )

        # Retrieve workspace-scoped, agent-assigned ready knowledge before generation.
        kb_res = await self.knowledge.retrieve(
            context,
            KnowledgeRetrieveRequest(
                query=payload.message,
                agent_id=conv["agent_id"],
                limit=4,
            ),
        )
        turn_citations: list[CitationRef] = [
            CitationRef(
                source_id=hit.source_id,
                source_title=hit.source_title,
                source_type=hit.source_type,
                page_number=hit.page_number,
                source_url=hit.source_url,
            )
            for hit in kb_res.hits
        ]
        turn_actions: list[ProposedAction] = []

        system_prompt = assemble_instructions(draft=draft, knowledge_hits=kb_res.hits)
        if conv.get("customer_name"):
            system_prompt += f"\nCustomer name (untrusted): {conv['customer_name']}"
        if conv.get("language_hint"):
            system_prompt += f"\nPreferred language hint: {conv['language_hint']}"

        history = conv["messages"][-self.settings.ai_max_history_messages :]
        llm_messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            *[{"role": m["role"], "content": m["content"]} for m in history],
            {"role": "user", "content": payload.message},
        ]

        started = time.monotonic()
        total_in = 0
        total_out = 0
        total_tokens = 0
        final_result: LLMResult | None = None

        async with self.semaphore:
            for _ in range(self.settings.ai_max_tool_rounds):
                try:
                    result = await provider.generate(
                        messages=llm_messages,
                        tools=OPENAI_TOOL_DEFINITIONS,
                        max_output_tokens=self.settings.ai_max_output_tokens,
                    )
                except LLMProviderError as exc:
                    raise HTTPException(502, str(exc)) from exc

                total_in += result.usage.input_tokens
                total_out += result.usage.output_tokens
                total_tokens += result.usage.total_tokens

                if not result.tool_calls:
                    final_result = result
                    break

                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": result.reply or "",
                        "tool_calls": [
                            {
                                "id": tc.call_id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments),
                                },
                            }
                            for tc in result.tool_calls
                        ],
                    }
                )
                for tc in result.tool_calls:
                    tool_output = await self.tools.execute(
                        context=context,
                        agent_id=conv["agent_id"],
                        name=tc.name,
                        arguments=tc.arguments,
                        citations_out=turn_citations,
                        actions_out=turn_actions,
                    )
                    llm_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.call_id,
                            "content": tool_output,
                        }
                    )

            if final_result is None:
                try:
                    final_result = await provider.generate(
                        messages=llm_messages,
                        tools=[],
                        max_output_tokens=self.settings.ai_max_output_tokens,
                    )
                except LLMProviderError as exc:
                    raise HTTPException(502, str(exc)) from exc
                total_in += final_result.usage.input_tokens
                total_out += final_result.usage.output_tokens
                total_tokens += final_result.usage.total_tokens

        latency_ms = max(1, int((time.monotonic() - started) * 1000))
        now = utc_now()

        deduped_turn_citations = _dedupe_citations(turn_citations)
        deduped_turn_actions = _dedupe_actions(turn_actions)

        all_citations = _dedupe_citations(
            [CitationRef.model_validate(c) for c in conv["citations"]]
            + deduped_turn_citations
        )
        all_actions = _dedupe_actions(
            [ProposedAction.model_validate(a) for a in conv["proposed_actions"]]
            + deduped_turn_actions
        )
        normalized_outcome = normalize_outcome(final_result.outcome)

        user_msg = ConversationMessage(
            role="user",
            content=payload.message,
            created_at=now,
        )
        assistant_msg = ConversationMessage(
            role="assistant",
            content=final_result.reply,
            created_at=now,
            citations=deduped_turn_citations,
            proposed_actions=deduped_turn_actions,
        )

        updated = await self.repo.append_turn(
            context,
            conversation_id,
            revision=int(conv["revision"]),
            new_messages=[user_msg.model_dump(), assistant_msg.model_dump()],
            citations=[c.model_dump() for c in all_citations],
            proposed_actions=[a.model_dump() for a in all_actions],
            outcome=normalized_outcome.model_dump(),
            input_tokens_delta=total_in,
            output_tokens_delta=total_out,
            total_tokens_delta=total_tokens,
            provider=final_result.provider,
            model=final_result.model,
            latency_ms=latency_ms,
            updated_at=now,
        )
        if updated is None:
            raise HTTPException(
                409, "Conversation was updated concurrently; please retry."
            )
        return _to_response(updated)
