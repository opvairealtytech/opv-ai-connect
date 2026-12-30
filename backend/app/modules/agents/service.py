from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import datetime

from bson import ObjectId
from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.db.base import utc_now
from app.db.exceptions import DuplicateRecordError
from app.db.migration_v9 import SCHEMA_KEY, SCHEMA_VERSION_COLLECTION
from app.db.repository import Database
from app.modules.agents.models import (
    AgentConfiguration,
    AgentDocument,
    AgentStatus,
    AgentVersionDocument,
)
from app.modules.agents.schemas import AgentCreate
from app.modules.audit.models import AuditMetadata
from app.modules.audit.repository import AuditLogRepository
from app.modules.audit.schemas import AuditLogCreate
from app.modules.auth.authorization import AuthorizedOrganizationPrincipal
from app.modules.knowledge.mongo_repository import MongoKnowledgeRepository


def _mongo_now() -> datetime:
    # Keep initial and replay responses identical at BSON millisecond precision.
    now = utc_now()
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def configuration_from_create(data: AgentCreate) -> AgentConfiguration:
    return AgentConfiguration.model_validate(data.model_dump())


def configuration_hash(configuration: AgentConfiguration) -> str:
    payload = configuration.model_dump(mode="json")
    if not configuration.knowledge_revisions:
        payload.pop("knowledge_revisions")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


async def _validate_selection(
    database: Database,
    org: ObjectId,
    config: AgentConfiguration,
    session: AsyncClientSession,
) -> None:
    pins = config.knowledge_revisions
    if not pins:
        return
    marker = await database[SCHEMA_VERSION_COLLECTION].find_one(
        {"_id": SCHEMA_KEY, "version": {"$gte": 10}}, session=session
    )
    if not marker or not await MongoKnowledgeRepository(database).eligible(
        str(org), pins, session
    ):
        raise HTTPException(409, "Knowledge unavailable")


async def _audit(
    database: Database,
    authorized: AuthorizedOrganizationPrincipal,
    action: str,
    request_id: str,
    session: AsyncClientSession,
) -> None:
    await AuditLogRepository(database).append(
        authorized.context,
        AuditLogCreate(
            action=action,
            resource_type="organization",
            resource_id=authorized.organization.id,
            request_id=request_id,
            sanitized_metadata=AuditMetadata(source="api", result="success"),
        ),
        session=session,
    )


async def _transaction[T](
    database: Database, apply: Callable[[AsyncClientSession], Awaitable[T]]
) -> T:
    try:
        async with database.client.start_session() as session:
            # A concurrent insert of the same unique key may race our snapshot.
            # Re-read once in a fresh transaction to distinguish replay from conflict.
            try:
                return await session.with_transaction(apply)
            except DuplicateKeyError:
                return await session.with_transaction(apply)
    except DuplicateKeyError:
        raise HTTPException(409, "Agent conflict") from None
    except (PyMongoError, DuplicateRecordError):
        raise HTTPException(503, "Agent transaction unavailable") from None


async def create_agent(
    database: Database,
    authorized: AuthorizedOrganizationPrincipal,
    data: AgentCreate,
    *,
    idempotency_key: str | None,
    request_id: str,
) -> AgentDocument:
    draft = configuration_from_create(data)
    digest = configuration_hash(draft)
    org = authorized.organization.id
    key = {
        "organization_id": org,
        "actor_user_id": authorized.principal.user.id,
        "operation": "agent.create",
        "idempotency_key": idempotency_key,
    }

    async def apply(session: AsyncClientSession) -> AgentDocument:
        requests = database["agent_create_requests"]
        definitions = database["agent_definitions"]
        if idempotency_key:
            replay = await requests.find_one(key, session=session)
            if replay is not None:
                if replay["payload_hash"] != digest:
                    raise HTTPException(409, "Idempotency key conflict")
                existing = await definitions.find_one(
                    {
                        "organization_id": org,
                        "_id": replay["agent_id"],
                        "deleted_at": None,
                    },
                    session=session,
                )
                if existing is None:
                    raise HTTPException(503, "Create replay unavailable")
                return AgentDocument.model_validate(existing)
        now = _mongo_now()
        await _validate_selection(database, org, draft, session)
        agent = AgentDocument(
            organization_id=org,
            name=draft.name,
            normalized_name=" ".join(draft.name.lower().split()),
            description=draft.description,
            template=draft.template,
            purpose=draft.purpose,
            draft=draft,
            revision=1,
            status=AgentStatus.ACTIVE,
            created_at=now,
            updated_at=now,
        )
        await definitions.insert_one(agent.to_bson(), session=session)
        if idempotency_key:
            await requests.insert_one(
                {
                    **key,
                    "payload_hash": digest,
                    "agent_id": agent.id,
                    "created_at": now,
                },
                session=session,
            )
        await _audit(database, authorized, "agent.created", request_id, session)
        return agent

    return await _transaction(database, apply)


async def _change(
    database: Database,
    authorized: AuthorizedOrganizationPrincipal,
    agent_id: ObjectId,
    revision: int,
    changes: dict[str, object],
    session: AsyncClientSession | None = None,
) -> AgentDocument:
    scope = {
        "_id": agent_id,
        "organization_id": authorized.organization.id,
        "deleted_at": None,
    }
    agents = database["agent_definitions"]
    try:
        raw = await agents.find_one_and_update(
            {**scope, "status": "active", "revision": revision},
            {"$set": {**changes, "updated_at": utc_now()}, "$inc": {"revision": 1}},
            session=session,
            return_document=ReturnDocument.AFTER,
        )
        if raw is None:
            if await agents.find_one(scope, {"_id": 1}, session=session) is None:
                raise HTTPException(404, "Agent not found")
            raise HTTPException(409, "Agent archived or revision conflict")
    except DuplicateKeyError:
        raise HTTPException(409, "Agent name conflict") from None
    except PyMongoError:
        if session is not None:
            raise
        raise HTTPException(503, "Agent storage unavailable") from None
    return AgentDocument.model_validate(raw)


async def update_agent(
    database: Database,
    authorized: AuthorizedOrganizationPrincipal,
    agent_id: ObjectId,
    revision: int,
    data: AgentCreate,
) -> AgentDocument:
    draft = configuration_from_create(data)
    changes: dict[str, object] = {
        "name": draft.name,
        "normalized_name": " ".join(draft.name.lower().split()),
        "description": draft.description,
        "template": draft.template,
        "purpose": draft.purpose,
        "draft": draft.model_dump(mode="json"),
    }
    if not draft.knowledge_revisions:
        return await _change(database, authorized, agent_id, revision, changes)

    async def apply(session: AsyncClientSession) -> AgentDocument:
        await _validate_selection(database, authorized.organization.id, draft, session)
        return await _change(database, authorized, agent_id, revision, changes, session)

    return await _transaction(database, apply)


async def archive_agent(
    database: Database,
    authorized: AuthorizedOrganizationPrincipal,
    agent_id: ObjectId,
    revision: int,
) -> AgentDocument:
    return await _change(
        database, authorized, agent_id, revision, {"status": "archived"}
    )


async def publish_agent(
    database: Database,
    authorized: AuthorizedOrganizationPrincipal,
    agent_id: ObjectId,
    revision: int,
    request_id: str,
    idempotency_key: str | None = None,
) -> AgentVersionDocument:
    org = authorized.organization.id
    scope = {"organization_id": org, "agent_id": agent_id}
    key = {
        **scope,
        "actor_user_id": authorized.principal.user.id,
        "operation": "agent.publish",
        "idempotency_key": idempotency_key,
    }
    identity = {"organization_id": org, "_id": agent_id, "deleted_at": None}

    def digest(config: AgentConfiguration) -> str:
        payload = f"agent.publish:{agent_id}:{revision}"
        if config.knowledge_revisions:
            payload += ":" + configuration_hash(config)
        return hashlib.sha256(payload.encode()).hexdigest()

    async def apply(session: AsyncClientSession) -> AgentVersionDocument:
        versions = database["agent_versions"]
        requests = database["agent_publish_requests"]
        agents = database["agent_definitions"]
        agent = await agents.find_one(identity, session=session)
        if agent is None:
            raise HTTPException(404, "Agent not found")
        if idempotency_key:
            replay = await requests.find_one(key, session=session)
            if replay is not None:
                stored = await versions.find_one(
                    {**scope, "_id": replay["version_id"]}, session=session
                )
                if stored is None:
                    raise HTTPException(503, "Publish replay unavailable")
                snapshot = AgentVersionDocument.model_validate(stored)
                if replay["payload_hash"] != digest(
                    snapshot.configuration
                ) or snapshot.configuration_hash != configuration_hash(
                    snapshot.configuration
                ):
                    raise HTTPException(409, "Idempotency key conflict")
                return snapshot
        if agent["revision"] != revision or agent["status"] != "active":
            raise HTTPException(409, "Agent archived or revision conflict")
        config = AgentConfiguration.model_validate(agent["draft"])
        await _validate_selection(database, org, config, session)
        fingerprint = configuration_hash(config)
        previous = await versions.find_one(
            {**scope, "configuration_hash": fingerprint}, session=session
        )
        if previous is not None and previous["_id"] == agent.get("current_version_id"):
            raise HTTPException(409, "Configuration already current")
        historical = AgentVersionDocument.model_validate(previous) if previous else None
        if historical and historical.configuration != config:
            raise HTTPException(409, "Configuration conflict")
        version_id = historical.id if historical else ObjectId()
        now = _mongo_now()
        # Serialize competing publishers on the parent before allocating ordinals.
        updated = await agents.update_one(
            {**identity, "revision": revision, "status": "active"},
            {
                "$set": {"current_version_id": version_id, "updated_at": now},
                "$inc": {"revision": 1},
            },
            session=session,
        )
        if updated.modified_count != 1:
            raise HTTPException(409, "Revision conflict")
        if historical is None:
            last = await versions.find_one(
                scope, sort=[("ordinal", -1)], session=session
            )
            ordinal = (
                AgentVersionDocument.model_validate(last).ordinal + 1 if last else 1
            )
            version = AgentVersionDocument(
                organization_id=org,
                agent_id=agent_id,
                id=version_id,
                ordinal=ordinal,
                configuration_hash=fingerprint,
                configuration=config,
                published_at=now,
            )
            await versions.insert_one(version.to_bson(), session=session)
        else:
            version = historical
        if idempotency_key:
            await requests.insert_one(
                {
                    **key,
                    "payload_hash": digest(config),
                    "version_id": version.id,
                    "created_at": now,
                },
                session=session,
            )
        await _audit(database, authorized, "agent.published", request_id, session)
        return version

    return await _transaction(database, apply)
