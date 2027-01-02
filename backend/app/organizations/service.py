"""Workspace operations with server-derived tenant access."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.database import MongoDatabase, utc_now
from app.dependencies import Principal
from app.organizations.repository import OrganizationRepository
from app.organizations.schemas import (
    OrganizationCreate,
    OrganizationList,
    OrganizationResponse,
    OrganizationRole,
)


@dataclass(frozen=True, slots=True)
class OrganizationContext:
    """Trusted context for future tenant-owned resources, including agents."""

    organization_id: str
    actor_user_id: str
    role: OrganizationRole


class OrganizationService:
    def __init__(
        self, database: MongoDatabase, repository: OrganizationRepository
    ) -> None:
        self.database = database
        self.repo = repository

    @staticmethod
    def _actor(principal: Principal) -> str:
        if (
            principal.user.get("status") != "active"
            or principal.user.get("email_verified") is not True
            or principal.user.get("phone_verified") is not True
        ):
            raise HTTPException(403, "Complete account verification first.")
        return principal.user_id

    async def _replay(
        self, user_id: str, data: OrganizationCreate, creation_key: str
    ) -> OrganizationResponse | None:
        existing = await self.repo.find_creation(user_id, creation_key)
        if existing is None:
            return None
        if existing["name"] != data.name:
            raise HTTPException(409, "Creation key was already used.")
        visible = await self.repo.find_accessible(user_id, str(existing["_id"]))
        if visible is None:
            raise HTTPException(404, "Workspace not found.")
        return OrganizationResponse.model_validate(visible)

    async def create(
        self, principal: Principal, data: OrganizationCreate, creation_key: str
    ) -> OrganizationResponse:
        user_id = self._actor(principal)
        try:
            existing = await self._replay(user_id, data, creation_key)
            if existing is not None:
                return existing

            organization_id = str(uuid4())
            now = utc_now()
            now = now.replace(microsecond=now.microsecond // 1000 * 1000)
            organization = {
                "_id": organization_id,
                "name": data.name,
                "created_by": user_id,
                "creation_key": creation_key,
                "status": "active",
                "created_at": now,
            }
            membership = {
                "_id": str(uuid4()),
                "organization_id": organization_id,
                "user_id": user_id,
                "role": "owner",
                "status": "active",
                "created_at": now,
            }
            try:
                async with self.database.transaction() as session:
                    await self.repo.create(organization, membership, session=session)
            except DuplicateKeyError as exc:
                replay = await self._replay(user_id, data, creation_key)
                if replay is None:
                    raise HTTPException(409, "Workspace creation conflict.") from exc
                return replay
            return OrganizationResponse(
                id=organization_id, name=data.name, role="owner", created_at=now
            )
        except PyMongoError as exc:
            raise HTTPException(
                503, "Workspace creation unavailable. Retry with the same key."
            ) from exc

    async def get(
        self, principal: Principal, organization_id: str
    ) -> OrganizationResponse:
        user_id = self._actor(principal)
        try:
            row = await self.repo.find_accessible(user_id, organization_id)
        except PyMongoError as exc:
            raise HTTPException(503, "Workspaces are unavailable.") from exc
        if row is None:
            raise HTTPException(404, "Workspace not found.")
        return OrganizationResponse.model_validate(row)

    async def list(
        self, principal: Principal, *, offset: int, limit: int
    ) -> OrganizationList:
        user_id = self._actor(principal)
        try:
            rows = await self.repo.list_accessible(
                user_id, offset=offset, limit=limit + 1
            )
        except PyMongoError as exc:
            raise HTTPException(503, "Workspaces are unavailable.") from exc
        return OrganizationList(
            items=[OrganizationResponse.model_validate(row) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    async def resolve_context(
        self, principal: Principal, organization_id: str
    ) -> OrganizationContext:
        workspace = await self.get(principal, organization_id)
        return OrganizationContext(workspace.id, principal.user_id, workspace.role)
