"""Agent management routes, all guarded by workspace membership."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.agents.repository import AgentRepository
from app.agents.schemas import (
    AgentCreate,
    AgentList,
    AgentOperationsResponse,
    AgentReadinessResponse,
    AgentResponse,
    AgentRestore,
    AgentUpdate,
    AgentVersionList,
    AgentVersionResponse,
    RevisionRequest,
    TemplateResponse,
)
from app.agents.service import AgentService
from app.agents.templates import list_templates
from app.database import MongoDatabase
from app.organizations.router import get_organization_context
from app.organizations.service import OrganizationContext

agent_router = APIRouter(
    prefix="/organizations/{organization_id}/agents", tags=["agents"]
)


def get_agent_service(request: Request) -> AgentService:
    database = getattr(request.app.state, "mongo_database", None)
    if not isinstance(database, MongoDatabase):
        raise HTTPException(503, "Agents are unavailable.")
    settings = getattr(request.app.state, "settings", None)
    ai_enabled = bool(getattr(settings, "ai_runtime_enabled", False))
    return AgentService(
        database, AgentRepository(database.db), ai_runtime_enabled=ai_enabled
    )


Context = Annotated[OrganizationContext, Depends(get_organization_context)]
Service = Annotated[AgentService, Depends(get_agent_service)]


@agent_router.get("/templates", response_model=list[TemplateResponse])
async def templates(context: Context) -> list[TemplateResponse]:
    # Membership is required even for starter templates.
    return list_templates()


@agent_router.post("", status_code=201, response_model=AgentResponse)
async def create_agent(
    data: AgentCreate,
    context: Context,
    service: Service,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> AgentResponse:
    return await service.create(context, data, str(idempotency_key))


@agent_router.get("", response_model=AgentList)
async def list_agents(
    context: Context,
    service: Service,
    include_archived: bool = False,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AgentList:
    return await service.list(
        context, include_archived=include_archived, offset=offset, limit=limit
    )


@agent_router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent(
    agent_id: UUID, context: Context, service: Service
) -> AgentResponse:
    return await service.get(context, str(agent_id))


@agent_router.put("/{agent_id}", response_model=AgentResponse)
async def update_agent(
    agent_id: UUID, data: AgentUpdate, context: Context, service: Service
) -> AgentResponse:
    return await service.update(context, str(agent_id), data)


@agent_router.post("/{agent_id}/publish", response_model=AgentResponse)
async def publish_agent(
    agent_id: UUID, data: RevisionRequest, context: Context, service: Service
) -> AgentResponse:
    return await service.publish(context, str(agent_id), data.revision)


@agent_router.post("/{agent_id}/restore", response_model=AgentResponse)
async def restore_agent(
    agent_id: UUID, data: AgentRestore, context: Context, service: Service
) -> AgentResponse:
    return await service.restore(context, str(agent_id), data)


@agent_router.post("/{agent_id}/archive", response_model=AgentResponse)
async def archive_agent(
    agent_id: UUID, data: RevisionRequest, context: Context, service: Service
) -> AgentResponse:
    return await service.archive(context, str(agent_id), data.revision)


@agent_router.get("/{agent_id}/versions", response_model=AgentVersionList)
async def versions(
    agent_id: UUID,
    context: Context,
    service: Service,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AgentVersionList:
    return await service.versions(context, str(agent_id), offset=offset, limit=limit)


@agent_router.get(
    "/{agent_id}/versions/{version_id}", response_model=AgentVersionResponse
)
async def version(
    agent_id: UUID, version_id: UUID, context: Context, service: Service
) -> AgentVersionResponse:
    return await service.version(context, str(agent_id), str(version_id))


@agent_router.get("/{agent_id}/readiness", response_model=AgentReadinessResponse)
async def agent_readiness(
    agent_id: UUID, context: Context, service: Service
) -> AgentReadinessResponse:
    return await service.readiness(context, str(agent_id))


@agent_router.get("/{agent_id}/operations", response_model=AgentOperationsResponse)
async def agent_operations(
    agent_id: UUID, context: Context, service: Service
) -> AgentOperationsResponse:
    return await service.operations(context, str(agent_id))
