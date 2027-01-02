"""Authenticated contacts and leads API, guarded by workspace membership."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.database import MongoDatabase
from app.organizations.router import get_organization_context
from app.organizations.service import OrganizationContext
from app.people.repository import PeopleRepository
from app.people.schemas import (
    ContactFields,
    ContactList,
    ContactResponse,
    ContactUpdate,
    LeadCreate,
    LeadList,
    LeadResponse,
    LeadStage,
    LeadUpdate,
)
from app.people.service import PeopleService

people_router = APIRouter(prefix="/organizations/{organization_id}", tags=["people"])


def get_people_service(request: Request) -> PeopleService:
    database = getattr(request.app.state, "mongo_database", None)
    if not isinstance(database, MongoDatabase):
        raise HTTPException(503, "People storage unavailable.")
    return PeopleService(PeopleRepository(database.db))


Context = Annotated[OrganizationContext, Depends(get_organization_context)]
Service = Annotated[PeopleService, Depends(get_people_service)]
CreationKey = Annotated[UUID, Header(alias="Idempotency-Key")]
Offset = Annotated[int, Query(ge=0, le=10000)]
Limit = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str, Query(max_length=80)]


@people_router.post("/contacts", status_code=201, response_model=ContactResponse)
async def create_contact(
    data: ContactFields,
    context: Context,
    service: Service,
    idempotency_key: CreationKey,
) -> ContactResponse:
    return await service.create_contact(context, data, str(idempotency_key))


@people_router.get("/contacts", response_model=ContactList)
async def list_contacts(
    context: Context,
    service: Service,
    offset: Offset = 0,
    limit: Limit = 25,
    q: Search = "",
) -> ContactList:
    return await service.list_contacts(
        context, offset=offset, limit=limit, search=q.strip()
    )


@people_router.get("/contacts/{contact_id}", response_model=ContactResponse)
async def get_contact(
    contact_id: UUID, context: Context, service: Service
) -> ContactResponse:
    return await service.get_contact(context, str(contact_id))


@people_router.put("/contacts/{contact_id}", response_model=ContactResponse)
async def update_contact(
    contact_id: UUID, data: ContactUpdate, context: Context, service: Service
) -> ContactResponse:
    return await service.update_contact(context, str(contact_id), data)


@people_router.post("/leads", status_code=201, response_model=LeadResponse)
async def create_lead(
    data: LeadCreate, context: Context, service: Service, idempotency_key: CreationKey
) -> LeadResponse:
    return await service.create_lead(context, data, str(idempotency_key))


@people_router.get("/leads", response_model=LeadList)
async def list_leads(
    context: Context,
    service: Service,
    offset: Offset = 0,
    limit: Limit = 25,
    q: Search = "",
    contact_id: UUID | None = None,
    stage: LeadStage | None = None,
) -> LeadList:
    return await service.list_leads(
        context,
        offset=offset,
        limit=limit,
        search=q.strip(),
        contact_id=str(contact_id) if contact_id else None,
        stage=stage,
    )


@people_router.get("/leads/{lead_id}", response_model=LeadResponse)
async def get_lead(lead_id: UUID, context: Context, service: Service) -> LeadResponse:
    return await service.get_lead(context, str(lead_id))


@people_router.put("/leads/{lead_id}", response_model=LeadResponse)
async def update_lead(
    lead_id: UUID, data: LeadUpdate, context: Context, service: Service
) -> LeadResponse:
    return await service.update_lead(context, str(lead_id), data)
