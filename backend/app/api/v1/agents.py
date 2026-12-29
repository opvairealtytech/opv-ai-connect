from __future__ import annotations

from typing import Annotated

from bson import ObjectId
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pymongo.errors import PyMongoError

from app.db.dependencies import get_database
from app.db.migration_v9 import runtime_v9_state
from app.db.repository import Database
from app.modules.agents.repository import AgentRepository
from app.modules.agents.schemas import (
    AgentCreate,
    AgentResponse,
    AgentUpdate,
    AgentVersionResponse,
)
from app.modules.agents.service import (
    archive_agent,
    configuration_hash,
    create_agent,
    publish_agent,
    update_agent,
)
from app.modules.auth.authorization import (
    AuthorizedOrganizationPrincipal,
    get_organization_principal,
)
from app.modules.roles.models import PermissionId

router = APIRouter(prefix="/organizations/{organization_id}/agents", tags=["Agents"])


def _require(authorized: AuthorizedOrganizationPrincipal, permission: str) -> None:
    privileged = {"agents.publish", "agents.restore", "agents.archive"}
    if permission in privileged:
        if not authorized.role.is_system_role or authorized.role.name not in (
            "Owner",
            "Administrator",
        ):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Forbidden")
    required: PermissionId = (
        "organization.read"
        if permission in {"agents.read", "agents.versions.read"}
        else "organization.update"
    )
    if not authorized.has_permission(required):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Forbidden")


async def require_v9(database: Database) -> None:
    try:
        state = await runtime_v9_state(database)
    except PyMongoError:
        raise HTTPException(503, "Agent storage unavailable") from None
    if (
        not isinstance(state["version"], int)
        or state["version"] not in (9, 10)
        or state["missing"]
    ):
        raise HTTPException(
            503,
            "Agent management requires approved and applied schema V9",
        )


@router.post("", response_model=AgentResponse, status_code=201)
async def create(
    data: AgentCreate,
    request: Request,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AgentResponse:
    await require_v9(database)
    _require(authorized, "agents.create")
    if idempotency_key is not None and not (1 <= len(idempotency_key) <= 128):
        raise HTTPException(400, "Invalid Idempotency-Key")
    agent = await create_agent(
        database,
        authorized,
        data,
        idempotency_key=idempotency_key,
        request_id=request.state.request_id,
    )
    return AgentResponse.from_document(agent)


@router.get("", response_model=list[AgentResponse])
async def list_agents(
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AgentResponse]:
    await require_v9(database)
    _require(authorized, "agents.read")
    documents = await AgentRepository(database).list_agents(
        authorized.organization.id, limit=limit, offset=offset
    )
    return [AgentResponse.from_document(document) for document in documents]


@router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent(
    agent_id: str,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
) -> AgentResponse:
    await require_v9(database)
    _require(authorized, "agents.read")
    if not ObjectId.is_valid(agent_id):
        raise HTTPException(404, "Agent not found")
    agent = await AgentRepository(database).get(
        authorized.organization.id, ObjectId(agent_id)
    )
    if agent is None:
        raise HTTPException(404, "Agent not found")
    return AgentResponse.from_document(agent)


@router.put("/{agent_id}", response_model=AgentResponse)
async def update(
    agent_id: str,
    data: AgentUpdate,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
) -> AgentResponse:
    await require_v9(database)
    _require(authorized, "agents.update")
    if not ObjectId.is_valid(agent_id):
        raise HTTPException(404, "Agent not found")
    agent = await update_agent(
        database, authorized, ObjectId(agent_id), data.revision, data.data
    )
    return AgentResponse.from_document(agent)


@router.post("/{agent_id}/publish")
async def publish(
    agent_id: str,
    revision: Annotated[int, Query(ge=1)],
    request: Request,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AgentVersionResponse:
    await require_v9(database)
    _require(authorized, "agents.publish")
    if not ObjectId.is_valid(agent_id):
        raise HTTPException(404, "Agent not found")
    if idempotency_key is not None and not (1 <= len(idempotency_key) <= 128):
        raise HTTPException(400, "Invalid Idempotency-Key")
    version = await publish_agent(
        database,
        authorized,
        ObjectId(agent_id),
        revision,
        request.state.request_id,
        idempotency_key=idempotency_key,
    )
    return AgentVersionResponse.from_document(version)


@router.get("/{agent_id}/versions", response_model=list[AgentVersionResponse])
async def versions(
    agent_id: str,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AgentVersionResponse]:
    await require_v9(database)
    _require(authorized, "agents.versions.read")
    if not ObjectId.is_valid(agent_id):
        raise HTTPException(404, "Agent not found")
    repo = AgentRepository(database)
    if await repo.get(authorized.organization.id, ObjectId(agent_id)) is None:
        raise HTTPException(404, "Agent not found")
    documents = await repo.list_versions(
        authorized.organization.id,
        ObjectId(agent_id),
        limit=limit,
        offset=offset,
    )
    return [AgentVersionResponse.from_document(document) for document in documents]


@router.get("/{agent_id}/versions/{version_id}", response_model=AgentVersionResponse)
async def get_version(
    agent_id: str,
    version_id: str,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
) -> AgentVersionResponse:
    await require_v9(database)
    _require(authorized, "agents.versions.read")
    if not ObjectId.is_valid(agent_id) or not ObjectId.is_valid(version_id):
        raise HTTPException(404, "Agent version not found")
    version = await AgentRepository(database).get_version(
        authorized.organization.id, ObjectId(agent_id), ObjectId(version_id)
    )
    if version is None:
        raise HTTPException(404, "Agent version not found")
    return AgentVersionResponse.from_document(version)


@router.post("/{agent_id}/restore", response_model=AgentResponse)
async def restore(
    agent_id: str,
    version_id: Annotated[str, Query(min_length=24, max_length=24)],
    revision: Annotated[int, Query(ge=1)],
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
) -> AgentResponse:
    await require_v9(database)
    _require(authorized, "agents.restore")
    if not ObjectId.is_valid(agent_id) or not ObjectId.is_valid(version_id):
        raise HTTPException(404, "Agent version not found")
    version = await AgentRepository(database).get_version(
        authorized.organization.id, ObjectId(agent_id), ObjectId(version_id)
    )
    if version is None:
        raise HTTPException(404, "Agent version not found")
    if configuration_hash(version.configuration) != version.configuration_hash:
        raise HTTPException(409, "Configuration conflict")
    data = AgentCreate.model_validate(version.configuration, from_attributes=True)
    agent = await update_agent(database, authorized, ObjectId(agent_id), revision, data)
    return AgentResponse.from_document(agent)


@router.post("/{agent_id}/archive", response_model=AgentResponse)
async def archive(
    agent_id: str,
    revision: Annotated[int, Query(ge=1)],
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(get_organization_principal)
    ],
    database: Annotated[Database, Depends(get_database)],
) -> AgentResponse:
    await require_v9(database)
    _require(authorized, "agents.archive")
    if not ObjectId.is_valid(agent_id):
        raise HTTPException(404, "Agent not found")
    agent = await archive_agent(database, authorized, ObjectId(agent_id), revision)
    return AgentResponse.from_document(agent)
