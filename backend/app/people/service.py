"""People operations; no delivery or autonomous actions in this module."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.database import utc_now
from app.organizations.service import OrganizationContext
from app.people.repository import PeopleRepository, Resource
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


def _db_errors[**P, T](
    function: Callable[P, Awaitable[T]],
) -> Callable[P, Awaitable[T]]:
    @wraps(function)
    async def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return await function(*args, **kwargs)
        except DuplicateKeyError as exc:
            raise HTTPException(
                409, "A contact with this identity already exists."
            ) from exc
        except PyMongoError as exc:
            raise HTTPException(
                503, "People storage unavailable. Retry safely."
            ) from exc

    return wrapped


def _contact(row: dict[str, Any]) -> ContactResponse:
    return ContactResponse.model_validate({**row, "id": row["_id"]})


def _lead(row: dict[str, Any]) -> LeadResponse:
    return LeadResponse.model_validate({**row, "id": row["_id"]})


class PeopleService:
    def __init__(self, repo: PeopleRepository) -> None:
        self.repo = repo

    @staticmethod
    def _require_write(context: OrganizationContext) -> None:
        if context.role not in ("owner", "admin"):
            raise HTTPException(403, "Workspace role cannot modify People records.")

    async def _get(
        self, resource: Resource, context: OrganizationContext, record_id: str
    ) -> dict[str, Any]:
        row = await self.repo.get(resource, context, record_id)
        if row is None:
            raise HTTPException(404, "Record not found.")
        return row

    async def _create(
        self,
        resource: Resource,
        context: OrganizationContext,
        data: dict[str, Any],
        key: str,
    ) -> dict[str, Any]:
        self._require_write(context)
        fingerprint = hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

        def replay(row: dict[str, Any]) -> dict[str, Any]:
            if row["creation_fingerprint"] != fingerprint:
                raise HTTPException(409, "Creation key was already used.")
            return row

        prior = await self.repo.find_creation(resource, context, key)
        if prior is not None:
            return replay(prior)
        if resource == "leads":
            await self._get("contacts", context, str(data["contact_id"]))
        now = utc_now()
        now = now.replace(microsecond=now.microsecond // 1000 * 1000)
        row = {
            **data,
            "_id": str(uuid4()),
            "organization_id": context.organization_id,
            "created_by": context.actor_user_id,
            "creation_key": key,
            "creation_fingerprint": fingerprint,
            "revision": 1,
            "created_at": now,
            "updated_at": now,
        }
        try:
            await self.repo.insert(resource, context, row)
        except DuplicateKeyError:
            prior = await self.repo.find_creation(resource, context, key)
            if prior is not None:
                return replay(prior)
            raise
        return row

    async def _update(
        self,
        resource: Resource,
        context: OrganizationContext,
        record_id: str,
        revision: int,
        changes: dict[str, Any],
    ) -> dict[str, Any]:
        self._require_write(context)
        now = utc_now()
        now = now.replace(microsecond=now.microsecond // 1000 * 1000)
        row = await self.repo.update(
            resource,
            context,
            record_id,
            revision,
            {**changes, "updated_at": now},
        )
        if row is not None:
            return row
        await self._get(resource, context, record_id)
        raise HTTPException(409, "Record changed. Refresh before retrying.")

    @_db_errors
    async def create_contact(
        self, context: OrganizationContext, data: ContactFields, key: str
    ) -> ContactResponse:
        payload = {**data.model_dump(mode="json"), "outreach_status": "unverified"}
        return _contact(await self._create("contacts", context, payload, key))

    @_db_errors
    async def get_contact(
        self, context: OrganizationContext, record_id: str
    ) -> ContactResponse:
        return _contact(await self._get("contacts", context, record_id))

    @_db_errors
    async def update_contact(
        self, context: OrganizationContext, record_id: str, data: ContactUpdate
    ) -> ContactResponse:
        return _contact(
            await self._update(
                "contacts",
                context,
                record_id,
                data.revision,
                data.model_dump(mode="json", exclude={"revision"}),
            )
        )

    @_db_errors
    async def list_contacts(
        self, context: OrganizationContext, *, offset: int, limit: int, search: str
    ) -> ContactList:
        rows = await self.repo.list(
            "contacts", context, offset=offset, limit=limit + 1, search=search
        )
        return ContactList(
            items=[_contact(row) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    @_db_errors
    async def create_lead(
        self, context: OrganizationContext, data: LeadCreate, key: str
    ) -> LeadResponse:
        return _lead(
            await self._create("leads", context, data.model_dump(mode="json"), key)
        )

    @_db_errors
    async def get_lead(
        self, context: OrganizationContext, record_id: str
    ) -> LeadResponse:
        return _lead(await self._get("leads", context, record_id))

    @_db_errors
    async def update_lead(
        self, context: OrganizationContext, record_id: str, data: LeadUpdate
    ) -> LeadResponse:
        return _lead(
            await self._update(
                "leads",
                context,
                record_id,
                data.revision,
                data.model_dump(mode="json", exclude={"revision"}),
            )
        )

    @_db_errors
    async def list_leads(
        self,
        context: OrganizationContext,
        *,
        offset: int,
        limit: int,
        search: str,
        contact_id: str | None,
        stage: LeadStage | None,
    ) -> LeadList:
        if contact_id is not None:
            await self._get("contacts", context, contact_id)
        rows = await self.repo.list(
            "leads",
            context,
            offset=offset,
            limit=limit + 1,
            search=search,
            contact_id=contact_id,
            stage=stage,
        )
        return LeadList(
            items=[_lead(row) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )
