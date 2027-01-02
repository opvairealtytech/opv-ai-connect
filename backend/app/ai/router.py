"""Workspace-scoped AI conversation routes for playground and runtime execution."""

from __future__ import annotations

import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.ai.provider import LLMProvider
from app.ai.schemas import (
    ConversationList,
    ConversationMode,
    ConversationResponse,
    SendMessageRequest,
    StartConversationRequest,
)
from app.ai.service import AIIntelligenceService
from app.config import Settings
from app.database import MongoDatabase
from app.organizations.router import get_organization_context
from app.organizations.service import OrganizationContext

ai_router = APIRouter(
    prefix="/organizations/{organization_id}",
    tags=["ai"],
)


def _get_ai_service(request: Request) -> AIIntelligenceService:
    db = getattr(request.app.state, "mongo_database", None)
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(db, MongoDatabase) or not isinstance(settings, Settings):
        raise HTTPException(503, "AI runtime is unavailable.")
    provider: LLMProvider | None = getattr(request.app.state, "ai_provider", None)
    semaphore: asyncio.Semaphore | None = getattr(
        request.app.state, "ai_semaphore", None
    )
    return AIIntelligenceService(
        settings=settings,
        database=db,
        provider=provider,
        semaphore=semaphore,
    )


Context = Annotated[OrganizationContext, Depends(get_organization_context)]
Service = Annotated[AIIntelligenceService, Depends(_get_ai_service)]


@ai_router.post(
    "/agents/{agent_id}/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_conversation(
    agent_id: UUID,
    payload: StartConversationRequest,
    context: Context,
    service: Service,
) -> ConversationResponse:
    return await service.start_conversation(context, str(agent_id), payload)


@ai_router.get(
    "/agents/{agent_id}/conversations",
    response_model=ConversationList,
)
async def list_conversations(
    agent_id: UUID,
    context: Context,
    service: Service,
    mode: ConversationMode | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 25,
) -> ConversationList:
    return await service.list_conversations(
        context, str(agent_id), mode=mode, limit=limit
    )


@ai_router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationResponse,
)
async def get_conversation(
    conversation_id: UUID,
    context: Context,
    service: Service,
) -> ConversationResponse:
    return await service.get_conversation(context, str(conversation_id))


@ai_router.post(
    "/conversations/{conversation_id}/messages",
    response_model=ConversationResponse,
)
async def send_message(
    conversation_id: UUID,
    payload: SendMessageRequest,
    context: Context,
    service: Service,
) -> ConversationResponse:
    return await service.send_message(context, str(conversation_id), payload)
