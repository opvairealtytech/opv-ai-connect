"""Workspace-scoped Communication Channel & Readiness API."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pymongo.errors import DuplicateKeyError

from app.communication.channel_repository import ChannelConnectionRepository
from app.communication.channel_schemas import (
    ChannelConnectionCreate,
    ChannelConnectionList,
    ChannelConnectionResponse,
    ChannelProductType,
    ProductReadinessItem,
    WorkspaceReadinessResponse,
)
from app.database import MongoDatabase, utc_now
from app.organizations.router import get_organization_context
from app.organizations.service import OrganizationContext

communication_router = APIRouter(
    prefix="/organizations/{organization_id}/communication",
    tags=["communication"],
)


def _repo(request: Request) -> ChannelConnectionRepository:
    db: MongoDatabase | None = getattr(request.app.state, "mongo_database", None)
    if db is None:
        raise HTTPException(503, "Database is not enabled.")
    return ChannelConnectionRepository(db.db)


Context = Annotated[OrganizationContext, Depends(get_organization_context)]
Repo = Annotated[ChannelConnectionRepository, Depends(_repo)]


def _to_response(row: dict[str, Any]) -> ChannelConnectionResponse:
    return ChannelConnectionResponse.model_validate({**row, "id": row["_id"]})


@communication_router.get("/readiness", response_model=WorkspaceReadinessResponse)
async def get_workspace_readiness(
    context: Context,
    repo: Repo,
) -> WorkspaceReadinessResponse:
    connections = await repo.list_by_org(context)
    counts = await repo.workspace_counts(context)
    product_types: tuple[ChannelProductType, ...] = (
        "whatsapp",
        "sms",
        "email",
        "telephony",
    )
    products: list[ProductReadinessItem] = []
    for ctype in product_types:
        matching = [c for c in connections if c["channel_type"] == ctype]
        pending_count = len(matching)
        label = (
            f"{pending_count} identity saved (provider verification pending)"
            if pending_count > 0
            else "Setup required (no provider connected)"
        )
        products.append(
            ProductReadinessItem(
                channel_type=ctype,
                connected_count=0,
                pending_count=pending_count,
                status_label=label,
            )
        )
    return WorkspaceReadinessResponse(products=products, **counts)


@communication_router.get("/channels", response_model=ChannelConnectionList)
async def list_channel_connections(
    context: Context,
    repo: Repo,
    channel_type: ChannelProductType | None = None,
) -> ChannelConnectionList:
    rows = await repo.list_by_org(context, channel_type=channel_type)
    return ChannelConnectionList(items=[_to_response(r) for r in rows])


@communication_router.post(
    "/channels",
    response_model=ChannelConnectionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_channel_connection(
    context: Context,
    repo: Repo,
    payload: ChannelConnectionCreate,
) -> ChannelConnectionResponse:
    if context.role not in ("owner", "admin"):
        raise HTTPException(
            403, "Channel management permission requires owner or admin role."
        )
    now = utc_now().replace(microsecond=0)
    doc: dict[str, Any] = {
        "_id": str(uuid4()),
        "organization_id": context.organization_id,
        "created_by": context.actor_user_id,
        "channel_type": payload.channel_type,
        "display_name": payload.display_name,
        "identifier": payload.identifier,
        "ownership": payload.ownership,
        "status": "pending_verification",
        "capabilities": payload.capabilities,
        "created_at": now,
        "updated_at": now,
    }
    try:
        await repo.insert(doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            409,
            "This channel identifier is already registered in this workspace.",
        ) from exc
    return _to_response(doc)


@communication_router.delete(
    "/channels/{channel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_channel_connection(
    context: Context,
    repo: Repo,
    channel_id: UUID,
) -> None:
    if context.role not in ("owner", "admin"):
        raise HTTPException(
            403, "Channel management permission requires owner or admin role."
        )
    deleted = await repo.delete(context, str(channel_id))
    if not deleted:
        raise HTTPException(404, "Channel connection not found.")
