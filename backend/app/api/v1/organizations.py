from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pymongo import ASCENDING
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId
from app.db.dependencies import get_database
from app.db.exceptions import DuplicateRecordError
from app.db.repository import Database
from app.modules.audit.models import AuditMetadata
from app.modules.audit.repository import AuditLogRepository
from app.modules.audit.schemas import AuditLogCreate
from app.modules.auth.authorization import (
    AuthorizedOrganizationPrincipal,
    parse_organization_id,
    require_permission,
    resolve_organization_principal,
)
from app.modules.auth.dependencies import get_completed_principal
from app.modules.auth.service import AuthPrincipal
from app.modules.memberships.invitation_service import authority, transaction
from app.modules.memberships.models import MembershipStatus
from app.modules.organizations.models import OrganizationDocument
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import (
    OrganizationCreate,
    OrganizationResponse,
    OrganizationUpdate,
)
from app.modules.organizations.service import initialize_organization

router = APIRouter(prefix="/organizations", tags=["Organizations"])


@router.post(
    "", response_model=OrganizationResponse, status_code=status.HTTP_201_CREATED
)
async def create_organization(
    data: OrganizationCreate,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_completed_principal)],
    database: Annotated[Database, Depends(get_database)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> OrganizationResponse:
    if idempotency_key is not None and not (1 <= len(idempotency_key) <= 128):
        raise HTTPException(status_code=400, detail="Invalid Idempotency-Key")
    organization = await initialize_organization(
        database,
        principal_user=principal.user,
        data=data,
        idempotency_key=idempotency_key,
        request_id=request.state.request_id,
    )
    return OrganizationResponse.from_document(organization)


@router.get("", response_model=list[OrganizationResponse])
async def list_organizations(
    principal: Annotated[AuthPrincipal, Depends(get_completed_principal)],
    database: Annotated[Database, Depends(get_database)],
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrganizationDocument]:
    memberships = database["memberships"].find(
        {"user_id": principal.user.id, "status": MembershipStatus.ACTIVE.value}
    )
    organization_ids = [document["organization_id"] async for document in memberships]
    if not organization_ids:
        return []
    documents = (
        database["organizations"]
        .find(
            {"_id": {"$in": organization_ids}, "status": "active", "deleted_at": None},
        )
        .sort([("name", ASCENDING), ("_id", ASCENDING)])
        .skip(offset)
        .limit(limit)
    )
    return [
        OrganizationDocument.model_validate(document) async for document in documents
    ]


@router.get("/{organization_id}", response_model=OrganizationResponse)
async def get_organization(
    authorized: Annotated[
        AuthorizedOrganizationPrincipal,
        Depends(require_permission("organization.read")),
    ],
) -> OrganizationDocument:
    return authorized.organization


@router.patch("/{organization_id}", response_model=OrganizationResponse)
async def update_organization(
    data: OrganizationUpdate,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal,
        Depends(require_permission("organization.update")),
    ],
    request: Request,
    database: Annotated[Database, Depends(get_database)],
) -> OrganizationDocument:
    async def apply(session: AsyncClientSession) -> OrganizationDocument:
        await authority(
            database,
            session,
            authorized.organization.id,
            authorized.principal.user.id,
            "organization.update",
        )
        organization = await OrganizationRepository(database).update(
            authorized.context, data, session=session
        )
        if organization is None:
            raise HTTPException(status_code=404, detail="Organization not found")
        await AuditLogRepository(database).append(
            authorized.context,
            AuditLogCreate(
                action="organization.updated",
                resource_type="organization",
                resource_id=authorized.organization.id,
                request_id=request.state.request_id,
                sanitized_metadata=AuditMetadata(
                    source="api",
                    result="success",
                    reason_code="organization_updated",
                    changed_fields=tuple(data.model_fields_set),
                ),
            ),
            session=session,
        )
        return organization

    try:
        return await transaction(database, apply)
    except DuplicateRecordError:
        raise HTTPException(409, "Organization conflict") from None


@router.get("/{organization_id}/permissions")
async def effective_permissions(
    organization_id: Annotated[MongoObjectId, Depends(parse_organization_id)],
    principal: Annotated[AuthPrincipal, Depends(get_completed_principal)],
    database: Annotated[Database, Depends(get_database)],
) -> list[str]:
    authorized = await resolve_organization_principal(
        database, principal, organization_id
    )
    return sorted(authorized.permissions)


@router.post("/{organization_id}/switch", response_model=OrganizationResponse)
async def switch_organization(
    organization_id: Annotated[MongoObjectId, Depends(parse_organization_id)],
    principal: Annotated[AuthPrincipal, Depends(get_completed_principal)],
    database: Annotated[Database, Depends(get_database)],
) -> OrganizationDocument:
    authorized = await resolve_organization_principal(
        database, principal, organization_id
    )
    if not authorized.has_permission("organization.read"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return authorized.organization
