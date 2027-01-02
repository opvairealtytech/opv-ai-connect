"""Authenticated workspace creation and discovery API."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.database import MongoDatabase
from app.dependencies import Principal, get_current_principal
from app.organizations.repository import OrganizationRepository
from app.organizations.schemas import (
    OrganizationCreate,
    OrganizationList,
    OrganizationResponse,
)
from app.organizations.service import OrganizationContext, OrganizationService

organization_router = APIRouter(prefix="/organizations", tags=["organizations"])


def get_organization_service(request: Request) -> OrganizationService:
    database = getattr(request.app.state, "mongo_database", None)
    if not isinstance(database, MongoDatabase):
        raise HTTPException(503, "Workspaces are unavailable.")
    return OrganizationService(database, OrganizationRepository(database.db))


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
WorkspaceService = Annotated[OrganizationService, Depends(get_organization_service)]


async def get_organization_context(
    organization_id: UUID, principal: CurrentPrincipal, service: WorkspaceService
) -> OrganizationContext:
    return await service.resolve_context(principal, str(organization_id))


@organization_router.post("", status_code=201, response_model=OrganizationResponse)
async def create_organization(
    data: OrganizationCreate,
    principal: CurrentPrincipal,
    service: WorkspaceService,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> OrganizationResponse:
    return await service.create(principal, data, str(idempotency_key))


@organization_router.get("", response_model=OrganizationList)
async def list_organizations(
    principal: CurrentPrincipal,
    service: WorkspaceService,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> OrganizationList:
    return await service.list(principal, offset=offset, limit=limit)


@organization_router.get("/{organization_id}", response_model=OrganizationResponse)
async def get_organization(
    organization_id: UUID, principal: CurrentPrincipal, service: WorkspaceService
) -> OrganizationResponse:
    return await service.get(principal, str(organization_id))
