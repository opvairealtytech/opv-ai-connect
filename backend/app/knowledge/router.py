"""Workspace-scoped Knowledge Base API endpoints."""

from __future__ import annotations

import base64
import binascii
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.agents.repository import AgentRepository
from app.database import MongoDatabase
from app.knowledge.repository import KnowledgeRepository
from app.knowledge.schemas import (
    KnowledgeAssignRequest,
    KnowledgeChunkResponse,
    KnowledgeRetrieveRequest,
    KnowledgeRetrieveResponse,
    KnowledgeSourceList,
    KnowledgeSourceResponse,
    KnowledgeTextCreate,
    KnowledgeUploadCreate,
    KnowledgeWebsiteCreate,
)
from app.knowledge.security import MAX_DOCUMENT_BYTES
from app.knowledge.service import KnowledgeService
from app.organizations.router import get_organization_context
from app.organizations.service import OrganizationContext

knowledge_router = APIRouter(
    prefix="/organizations/{organization_id}/knowledge",
    tags=["knowledge"],
)


def _service(request: Request) -> KnowledgeService:
    db: MongoDatabase | None = getattr(request.app.state, "mongo_database", None)
    if db is None:
        from fastapi import HTTPException

        raise HTTPException(503, "Database is not enabled.")
    return KnowledgeService(
        db,
        KnowledgeRepository(db.db),
        AgentRepository(db.db),
    )


Context = Annotated[OrganizationContext, Depends(get_organization_context)]
Service = Annotated[KnowledgeService, Depends(_service)]


@knowledge_router.get("/sources", response_model=KnowledgeSourceList)
async def list_sources(
    context: Context,
    service: Service,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    agent_id: UUID | None = None,
) -> KnowledgeSourceList:
    return await service.list_sources(
        context,
        offset=offset,
        limit=limit,
        agent_id=str(agent_id) if agent_id is not None else None,
    )


@knowledge_router.post(
    "/sources/text",
    response_model=KnowledgeSourceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_text_source(
    context: Context,
    service: Service,
    payload: KnowledgeTextCreate,
) -> KnowledgeSourceResponse:
    return await service.create_text_source(context, payload)


@knowledge_router.post(
    "/sources/website",
    response_model=KnowledgeSourceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_website_source(
    context: Context,
    service: Service,
    payload: KnowledgeWebsiteCreate,
) -> KnowledgeSourceResponse:
    return await service.create_website_source(context, payload)


@knowledge_router.post(
    "/sources/upload",
    response_model=KnowledgeSourceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document_source(
    context: Context,
    service: Service,
    payload: KnowledgeUploadCreate,
) -> KnowledgeSourceResponse:
    try:
        raw = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "Invalid base64 file payload.") from exc
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise HTTPException(422, "File exceeds the 5 MB maximum upload limit.")
    return await service.upload_document(
        context,
        title=payload.title or payload.filename,
        filename=payload.filename,
        content_bytes=raw,
    )


@knowledge_router.get(
    "/sources/{source_id}/chunks",
    response_model=list[KnowledgeChunkResponse],
)
async def list_source_chunks(
    context: Context,
    service: Service,
    source_id: UUID,
) -> list[KnowledgeChunkResponse]:
    return await service.list_chunks(context, str(source_id))


@knowledge_router.post(
    "/sources/{source_id}/reprocess",
    response_model=KnowledgeSourceResponse,
)
async def reprocess_source(
    context: Context,
    service: Service,
    source_id: UUID,
) -> KnowledgeSourceResponse:
    return await service.reprocess_source(context, str(source_id))


@knowledge_router.put(
    "/sources/{source_id}/assign",
    response_model=KnowledgeSourceResponse,
)
async def assign_source_agents(
    context: Context,
    service: Service,
    source_id: UUID,
    payload: KnowledgeAssignRequest,
) -> KnowledgeSourceResponse:
    return await service.assign_agents(context, str(source_id), payload.agent_ids)


@knowledge_router.delete(
    "/sources/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_source(
    context: Context,
    service: Service,
    source_id: UUID,
) -> None:
    await service.delete_source(context, str(source_id))


@knowledge_router.post("/retrieve", response_model=KnowledgeRetrieveResponse)
async def retrieve_knowledge(
    context: Context,
    service: Service,
    payload: KnowledgeRetrieveRequest,
) -> KnowledgeRetrieveResponse:
    return await service.retrieve(context, payload)
