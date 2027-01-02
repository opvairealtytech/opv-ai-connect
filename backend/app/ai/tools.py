"""Centralized, workspace-isolated AI tool registry (read-only & action previews)."""

from __future__ import annotations

import json
import re
from typing import Any

from app.agents.repository import AgentRepository
from app.ai.schemas import CitationRef, ProposedAction
from app.database import MongoDatabase
from app.knowledge.repository import KnowledgeRepository
from app.knowledge.schemas import KnowledgeRetrieveRequest
from app.knowledge.service import KnowledgeService
from app.organizations.service import OrganizationContext

OPENAI_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_business_knowledge",
            "description": "Search workspace knowledge assigned to this AI employee.",
            "strict": True,
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["query"],
                "properties": {"query": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_customer",
            "description": "Look up a workspace customer contact by email or phone.",
            "strict": True,
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["query"],
                "properties": {"query": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_human_callback",
            "description": "Propose a human callback request (preview only).",
            "strict": True,
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["reason"],
                "properties": {"reason": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_appointment",
            "description": "Propose an appointment request (preview only).",
            "strict": True,
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["service", "preferred_datetime"],
                "properties": {
                    "service": {"type": "string"},
                    "preferred_datetime": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_followup",
            "description": "Propose a follow-up action (preview only).",
            "strict": True,
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["summary"],
                "properties": {"summary": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_agent_handover",
            "description": "Propose handing over to a specialist or human team.",
            "strict": True,
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["target_team", "reason"],
                "properties": {
                    "target_team": {"type": "string"},
                    "reason": {"type": "string"},
                },
            },
        },
    },
]

_PREVIEW_ACTIONS = {
    "prepare_customer_update",
    "prepare_lead_creation",
    "prepare_lead_update",
    "request_human_callback",
    "request_appointment",
    "propose_followup",
    "propose_agent_handover",
}


class ToolRegistry:
    """Executes read-only tools and captures previews without mutating data."""

    def __init__(self, database: MongoDatabase) -> None:
        self._db = database
        self._knowledge = KnowledgeService(
            database,
            KnowledgeRepository(database.db),
            AgentRepository(database.db),
        )

    async def execute(
        self,
        *,
        context: OrganizationContext,
        agent_id: str,
        name: str,
        arguments: dict[str, Any],
        citations_out: list[CitationRef],
        actions_out: list[ProposedAction],
    ) -> str:
        # Never trust organization_id or agent_id from LLM arguments.
        if name == "search_business_knowledge":
            query = str(arguments.get("query") or "").strip()[:300]
            if not query:
                return json.dumps({"hits": []})
            res = await self._knowledge.retrieve(
                context,
                KnowledgeRetrieveRequest(query=query, agent_id=agent_id, limit=4),
            )
            for hit in res.hits:
                citations_out.append(
                    CitationRef(
                        source_id=hit.source_id,
                        source_title=hit.source_title,
                        source_type=hit.source_type,
                        page_number=hit.page_number,
                        source_url=hit.source_url,
                    )
                )
            return json.dumps(
                {
                    "hits": [
                        {
                            "source_title": h.source_title,
                            "page_number": h.page_number,
                            "source_url": h.source_url,
                            "untrusted_content": h.untrusted_content[:600],
                        }
                        for h in res.hits
                    ]
                }
            )

        if name == "find_customer":
            q = str(arguments.get("query") or "").strip()[:120]
            if not q:
                return json.dumps({"found": False})
            regex = {"$regex": re.escape(q), "$options": "i"}
            row = await self._db.db["contacts"].find_one(
                {
                    "organization_id": context.organization_id,
                    "$or": [
                        {"email": regex},
                        {"phone_number": regex},
                        {"display_name": regex},
                    ],
                }
            )
            if row is None:
                return json.dumps({"found": False})
            return json.dumps(
                {
                    "found": True,
                    "display_name": row["display_name"],
                    "outreach_status": row["outreach_status"],
                }
            )

        if name in _PREVIEW_ACTIONS:
            safe_args = {
                str(k)[:40]: str(v)[:300]
                for k, v in arguments.items()
                if k not in ("organization_id", "agent_id", "user_id")
            }
            actions_out.append(
                ProposedAction(
                    action=name,
                    summary=f"Proposed {name.replace('_', ' ')}",
                    arguments=safe_args,
                )
            )
            return json.dumps(
                {
                    "preview_recorded": True,
                    "executed": False,
                    "note": "Requires explicit confirmation and connected runtime.",
                }
            )

        return json.dumps({"error": "Tool not permitted."})
