"""Agent management, immutable publications and safe draft-only restores."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import wraps
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.agents.repository import AgentRepository
from app.agents.schemas import (
    AgentCreate,
    AgentDraft,
    AgentList,
    AgentOperationsMetric,
    AgentOperationsResponse,
    AgentReadinessResponse,
    AgentResponse,
    AgentRestore,
    AgentUpdate,
    AgentVersionList,
    AgentVersionResponse,
)
from app.agents.templates import template_draft
from app.database import MongoDatabase, utc_now
from app.organizations.service import OrganizationContext


def _agent(row: dict[str, Any]) -> AgentResponse:
    return AgentResponse.model_validate({**row, "id": row["_id"]})


def _version(row: dict[str, Any]) -> AgentVersionResponse:
    return AgentVersionResponse.model_validate({**row, "id": row["_id"]})


def _now() -> datetime:
    now = utc_now()
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def _db_errors[**P, T](
    function: Callable[P, Awaitable[T]],
) -> Callable[P, Awaitable[T]]:
    @wraps(function)
    async def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return await function(*args, **kwargs)
        except PyMongoError as exc:
            raise HTTPException(
                503, "Agent storage unavailable. Refresh before retrying."
            ) from exc

    return wrapped


class AgentService:
    def __init__(
        self,
        database: MongoDatabase,
        repo: AgentRepository,
        *,
        ai_runtime_enabled: bool = False,
    ) -> None:
        self.database = database
        self.repo = repo
        self.ai_runtime_enabled = ai_runtime_enabled

    @staticmethod
    def require_write(context: OrganizationContext) -> None:
        if context.role not in ("owner", "admin"):
            raise HTTPException(403, "Agent management permission required.")

    async def _get(
        self,
        context: OrganizationContext,
        agent_id: str,
        *,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any]:
        row = await self.repo.get(context, agent_id, session=session)
        if row is None:
            raise HTTPException(404, "Agent not found.")
        return row

    async def _mutable(
        self,
        context: OrganizationContext,
        agent_id: str,
        revision: int,
        *,
        session: AsyncClientSession,
    ) -> dict[str, Any]:
        row = await self._get(context, agent_id, session=session)
        if row["status"] != "active":
            raise HTTPException(409, "Archived agents cannot be changed.")
        if row["revision"] != revision:
            raise HTTPException(409, "Agent changed. Refresh and retry.")
        return row

    async def _audit(
        self,
        context: OrganizationContext,
        row: dict[str, Any],
        event: str,
        *,
        session: AsyncClientSession,
    ) -> None:
        await self.repo.audit(
            context,
            str(row["_id"]),
            {
                "_id": str(uuid4()),
                "event_type": event,
                "revision": row["revision"],
                "created_at": _now(),
            },
            session=session,
        )

    async def _replay(
        self, context: OrganizationContext, data: AgentCreate, key: str
    ) -> AgentResponse | None:
        row = await self.repo.find_creation(context, key)
        if row is None:
            return None
        if (
            row["creation_name"] != data.name
            or row["creation_template"] != data.template
        ):
            raise HTTPException(409, "Creation key was already used.")
        return _agent(row)

    @_db_errors
    async def create(
        self, context: OrganizationContext, data: AgentCreate, key: str
    ) -> AgentResponse:
        self.require_write(context)
        replay = await self._replay(context, data, key)
        if replay is not None:
            return replay
        now = _now()
        row: dict[str, Any] = {
            "_id": str(uuid4()),
            "creation_key": key,
            "creation_name": data.name,
            "creation_template": data.template,
            "draft": template_draft(data.template, data.name).model_dump(),
            "status": "active",
            "revision": 1,
            "version_number": 0,
            "published_version_id": None,
            "created_at": now,
            "updated_at": now,
        }
        try:
            async with self.database.transaction() as session:
                await self.repo.create(context, row, session=session)
                await self._audit(context, row, "created", session=session)
        except DuplicateKeyError as exc:
            replay = await self._replay(context, data, key)
            if replay is None:
                raise HTTPException(409, "Agent creation conflict.") from exc
            return replay
        return _agent({**row, "organization_id": context.organization_id})

    @_db_errors
    async def get(self, context: OrganizationContext, agent_id: str) -> AgentResponse:
        return _agent(await self._get(context, agent_id))

    @_db_errors
    async def list(
        self,
        context: OrganizationContext,
        *,
        include_archived: bool,
        offset: int,
        limit: int,
    ) -> AgentList:
        rows = await self.repo.list(
            context,
            include_archived=include_archived,
            offset=offset,
            limit=limit + 1,
        )
        return AgentList(
            items=[_agent(row) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    async def _change(
        self,
        context: OrganizationContext,
        agent_id: str,
        revision: int,
        changes: dict[str, Any],
        event: str,
        *,
        session: AsyncClientSession,
    ) -> AgentResponse:
        row = await self.repo.mutate(
            context,
            agent_id,
            revision,
            {**changes, "updated_at": _now()},
            session=session,
        )
        if row is None:
            raise HTTPException(409, "Agent changed. Refresh and retry.")
        await self._audit(context, row, event, session=session)
        return _agent(row)

    @_db_errors
    async def update(
        self, context: OrganizationContext, agent_id: str, data: AgentUpdate
    ) -> AgentResponse:
        self.require_write(context)
        async with self.database.transaction() as session:
            await self._mutable(context, agent_id, data.revision, session=session)
            result = await self._change(
                context,
                agent_id,
                data.revision,
                {"draft": data.draft.model_dump()},
                "updated",
                session=session,
            )
        return result

    @_db_errors
    async def publish(
        self, context: OrganizationContext, agent_id: str, revision: int
    ) -> AgentResponse:
        self.require_write(context)
        async with self.database.transaction() as session:
            row = await self._mutable(context, agent_id, revision, session=session)
            configuration = AgentDraft.model_validate(row["draft"]).model_dump()
            version_id = str(uuid4())
            number = int(row["version_number"]) + 1
            await self.repo.insert_version(
                context,
                agent_id,
                {
                    "_id": version_id,
                    "number": number,
                    "configuration": configuration,
                    "published_at": _now(),
                },
                session=session,
            )
            result = await self._change(
                context,
                agent_id,
                revision,
                {"published_version_id": version_id, "version_number": number},
                "published",
                session=session,
            )
        return result

    @_db_errors
    async def restore(
        self, context: OrganizationContext, agent_id: str, data: AgentRestore
    ) -> AgentResponse:
        self.require_write(context)
        async with self.database.transaction() as session:
            await self._mutable(context, agent_id, data.revision, session=session)
            version = await self.repo.get_version(
                context, agent_id, data.version_id, session=session
            )
            if version is None:
                raise HTTPException(404, "Agent version not found.")
            draft = AgentDraft.model_validate(version["configuration"])
            # Deliberately do not change the live publication pointer.
            result = await self._change(
                context,
                agent_id,
                data.revision,
                {"draft": draft.model_dump()},
                "restored",
                session=session,
            )
        return result

    @_db_errors
    async def archive(
        self, context: OrganizationContext, agent_id: str, revision: int
    ) -> AgentResponse:
        self.require_write(context)
        async with self.database.transaction() as session:
            await self._mutable(context, agent_id, revision, session=session)
            result = await self._change(
                context,
                agent_id,
                revision,
                {"status": "archived"},
                "archived",
                session=session,
            )
        return result

    @_db_errors
    async def versions(
        self, context: OrganizationContext, agent_id: str, *, offset: int, limit: int
    ) -> AgentVersionList:
        await self._get(context, agent_id)
        rows = await self.repo.list_versions(
            context, agent_id, offset=offset, limit=limit + 1
        )
        return AgentVersionList(
            items=[_version(row) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    @_db_errors
    async def version(
        self, context: OrganizationContext, agent_id: str, version_id: str
    ) -> AgentVersionResponse:
        await self._get(context, agent_id)
        row = await self.repo.get_version(context, agent_id, version_id)
        if row is None:
            raise HTTPException(404, "Agent version not found.")
        return _version(row)

    @_db_errors
    async def readiness(
        self, context: OrganizationContext, agent_id: str
    ) -> AgentReadinessResponse:
        row = await self._get(context, agent_id)
        draft = AgentDraft.model_validate(row["draft"])
        assigned_ids = draft.knowledge_source_ids
        ready_count = 0
        if assigned_ids:
            ready_count = await self.database.db["knowledge_sources"].count_documents(
                {
                    "organization_id": context.organization_id,
                    "_id": {"$in": assigned_ids},
                    "status": "ready",
                }
            )
        else:
            ready_count = await self.database.db["knowledge_sources"].count_documents(
                {
                    "organization_id": context.organization_id,
                    "assigned_agent_ids": agent_id,
                    "status": "ready",
                }
            )
            assigned_ids = [
                str(d["_id"])
                for d in await self.database.db["knowledge_sources"]
                .find(
                    {
                        "organization_id": context.organization_id,
                        "assigned_agent_ids": agent_id,
                    }
                )
                .to_list(length=50)
            ]

        published = row.get("published_version_id") is not None
        paused = bool(draft.workflow_config and draft.workflow_config.paused)
        if row["status"] == "archived":
            lifecycle_state = "archived"
        elif paused:
            lifecycle_state = "paused"
        elif published:
            lifecycle_state = "published_waiting_runtime"
        else:
            lifecycle_state = "draft"

        missing: list[str] = []
        if not published:
            missing.append("Publish configuration to create an immutable version.")
        if draft.desired_channels:
            missing.append("Verify and connect desired communication channels.")
        if draft.template in ("instant_callback", "sales", "receptionist"):
            missing.append("Connect live Cloud Telephony provider.")
        if draft.template == "appointment":
            missing.append("Connect calendar availability provider.")
        if draft.template == "website_chatbot":
            missing.append("Embed authorized website widget.")
        if not self.ai_runtime_enabled:
            missing.append("Connect universal AI runtime before activating.")

        return AgentReadinessResponse(
            agent_id=agent_id,
            template=draft.template,
            configuration_saved=True,
            configuration_published=published,
            published_version_number=int(row["version_number"]),
            knowledge_assigned_count=len(assigned_ids),
            knowledge_ready_count=int(ready_count),
            channels_connected_count=0,
            lifecycle_state=lifecycle_state,
            missing_requirements=missing,
        )

    @_db_errors
    async def operations(
        self, context: OrganizationContext, agent_id: str
    ) -> AgentOperationsResponse:
        row = await self._get(context, agent_id)
        draft = AgentDraft.model_validate(row["draft"])
        tpl = draft.template

        if tpl == "instant_callback":
            tasks = (
                await self.database.db["callback_tasks"]
                .find({"organization_id": context.organization_id})
                .to_list(length=500)
            )
            metrics = [
                AgentOperationsMetric(label="New enquiries", value=len(tasks)),
                AgentOperationsMetric(
                    label="Waiting for callback",
                    value=sum(
                        1 for t in tasks if t.get("lifecycle_status") == "blocked"
                    ),
                ),
                AgentOperationsMetric(
                    label="Customers contacted",
                    value=sum(1 for t in tasks if int(t.get("attempt_count", 0)) > 0),
                ),
                AgentOperationsMetric(
                    label="Interested customers",
                    value=sum(
                        1 for t in tasks if t.get("customer_interest") == "interested"
                    ),
                ),
                AgentOperationsMetric(
                    label="Human callback requests",
                    value=sum(
                        1
                        for t in tasks
                        if t.get("lifecycle_status") == "human_callback_requested"
                    ),
                ),
                AgentOperationsMetric(
                    label="Appointment requests",
                    value=sum(
                        1
                        for t in tasks
                        if (t.get("outcome") or {}).get("appointment_requested") is True
                    ),
                ),
                AgentOperationsMetric(
                    label="Follow-ups",
                    value=sum(
                        1
                        for t in tasks
                        if t.get("lifecycle_status") == "follow_up_required"
                    ),
                ),
                AgentOperationsMetric(
                    label="Failed callbacks",
                    value=sum(
                        1 for t in tasks if t.get("lifecycle_status") == "failed"
                    ),
                ),
            ]
        elif tpl == "sales":
            metrics = [
                AgentOperationsMetric(label="Campaign contacts", value=0),
                AgentOperationsMetric(label="Eligible contacts", value=0),
                AgentOperationsMetric(label="Contacted customers", value=0),
                AgentOperationsMetric(label="Interested customers", value=0),
                AgentOperationsMetric(label="Not interested", value=0),
                AgentOperationsMetric(label="Follow-ups", value=0),
                AgentOperationsMetric(label="Appointment requests", value=0),
                AgentOperationsMetric(label="Human callback requests", value=0),
            ]
        elif tpl == "receptionist":
            metrics = [
                AgentOperationsMetric(label="Incoming calls", value=0),
                AgentOperationsMetric(label="Answered calls", value=0),
                AgentOperationsMetric(label="Customer enquiries", value=0),
                AgentOperationsMetric(label="Transfer requests", value=0),
                AgentOperationsMetric(label="Missed calls", value=0),
                AgentOperationsMetric(label="Follow-up requests", value=0),
            ]
        elif tpl == "customer_support":
            metrics = [
                AgentOperationsMetric(label="Support conversations", value=0),
                AgentOperationsMetric(label="Resolved requests", value=0),
                AgentOperationsMetric(label="Unresolved requests", value=0),
                AgentOperationsMetric(label="Human escalations", value=0),
            ]
        elif tpl == "appointment":
            metrics = [
                AgentOperationsMetric(label="Appointment requests", value=0),
                AgentOperationsMetric(label="Confirmed appointments", value=0),
                AgentOperationsMetric(label="Upcoming appointments", value=0),
                AgentOperationsMetric(label="Rescheduled appointments", value=0),
                AgentOperationsMetric(label="Cancelled appointments", value=0),
            ]
        elif tpl == "followup":
            metrics = [
                AgentOperationsMetric(label="Scheduled follow-ups", value=0),
                AgentOperationsMetric(label="Completed follow-ups", value=0),
                AgentOperationsMetric(label="Interested customers", value=0),
                AgentOperationsMetric(label="Unresponsive customers", value=0),
                AgentOperationsMetric(label="Stopped follow-ups", value=0),
                AgentOperationsMetric(label="Human callback requests", value=0),
            ]
        elif tpl == "website_chatbot":
            metrics = [
                AgentOperationsMetric(label="Website conversations", value=0),
                AgentOperationsMetric(label="Questions answered", value=0),
                AgentOperationsMetric(label="Enquiries generated", value=0),
                AgentOperationsMetric(label="Qualified leads", value=0),
                AgentOperationsMetric(label="Callback requests", value=0),
                AgentOperationsMetric(label="Human assistance requests", value=0),
            ]
        else:
            metrics = [
                AgentOperationsMetric(label="Conversations", value=0),
                AgentOperationsMetric(label="Outcomes recorded", value=0),
            ]

        return AgentOperationsResponse(
            agent_id=agent_id,
            template=tpl,
            metrics=metrics,
        )
