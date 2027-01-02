"""Enquiry ingestion (authenticated & public website) and Callback Dashboard API."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.agents.repository import AgentRepository
from app.auth.repository import AuthRepository
from app.auth.security import hmac_sha256
from app.callbacks.repository import CallbacksRepository
from app.callbacks.schemas import (
    CallbackDashboardResponse,
    CallbackTaskResponse,
    EnquiryIngestRequest,
    EnquiryIngestResponse,
    PublicEnquiryResponse,
)
from app.callbacks.service import CallbacksService
from app.config import Settings
from app.database import MongoDatabase
from app.organizations.router import get_organization_context
from app.organizations.service import OrganizationContext

callbacks_router = APIRouter(
    prefix="/organizations/{organization_id}/callbacks",
    tags=["callbacks"],
)
public_callbacks_router = APIRouter(
    prefix="/public/organizations/{organization_id}",
    tags=["public-enquiries"],
)


def _service(request: Request) -> CallbacksService:
    db: MongoDatabase | None = getattr(request.app.state, "mongo_database", None)
    if db is None:
        raise HTTPException(503, "Database is not enabled.")
    return CallbacksService(
        db,
        CallbacksRepository(db.db),
        AgentRepository(db.db),
    )


Context = Annotated[OrganizationContext, Depends(get_organization_context)]
Service = Annotated[CallbacksService, Depends(_service)]


@callbacks_router.post(
    "/enquiries",
    response_model=EnquiryIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_authenticated_enquiry(
    context: Context,
    service: Service,
    payload: EnquiryIngestRequest,
) -> EnquiryIngestResponse:
    return await service.ingest_enquiry(context, payload, enforce_role=True)


@callbacks_router.get("/dashboard", response_model=CallbackDashboardResponse)
async def callback_dashboard(
    context: Context,
    service: Service,
    source: str | None = None,
    lifecycle_status: str | None = None,
    next_action: str | None = None,
    lead_stage: str | None = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> CallbackDashboardResponse:
    return await service.dashboard(
        context,
        source=source,
        lifecycle_status=lifecycle_status,
        next_action=next_action,
        lead_stage=lead_stage,
        q=q,
        date_from=date_from,
        date_to=date_to,
    )


@callbacks_router.get("/tasks/{task_id}", response_model=CallbackTaskResponse)
async def get_callback_task(
    context: Context,
    service: Service,
    task_id: UUID,
) -> CallbackTaskResponse:
    return await service.get_task(context, str(task_id))


@public_callbacks_router.post(
    "/enquiries",
    response_model=PublicEnquiryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_public_website_enquiry(
    organization_id: UUID,
    payload: EnquiryIngestRequest,
    request: Request,
    service: Service,
) -> PublicEnquiryResponse:
    """Public website enquiry endpoint with rate limiting and workspace validation."""
    if payload.source not in ("website_form", "website_chatbot"):
        raise HTTPException(
            422,
            "Public endpoint accepts website_form or website_chatbot enquiries only.",
        )

    db: MongoDatabase = request.app.state.mongo_database
    settings: Settings = request.app.state.settings
    ip = request.client.host if request.client else "unknown"
    otp_secret = (
        settings.auth_otp_secret.get_secret_value()
        if settings.auth_otp_secret
        else "public-enquiry-fallback"
    )
    ip_hash = hmac_sha256(otp_secret, "pub_enq_ip", ip)
    allowed = await AuthRepository(db.db).increment_rate_limit(
        key=f"pub_enq:{organization_id}:{ip_hash}",
        limit=20,
        window_seconds=900,
    )
    if not allowed:
        raise HTTPException(
            429, "Too many enquiry submissions. Please try again later."
        )

    org = await db.db["organizations"].find_one(
        {"_id": str(organization_id), "status": "active"}
    )
    if org is None:
        raise HTTPException(404, "Workspace not found.")

    context = OrganizationContext(
        organization_id=str(organization_id),
        actor_user_id="public_website_enquiry",
        role="admin",
    )
    result = await service.ingest_enquiry(context, payload, enforce_role=False)
    return PublicEnquiryResponse(
        duplicate=result.duplicate,
        enquiry_id=result.enquiry_id,
        lifecycle_status=result.lifecycle_status,
    )
