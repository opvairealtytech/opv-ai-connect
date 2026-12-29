from __future__ import annotations

import hashlib
import json
from typing import Any, cast

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError

from app.db.base import MongoObjectId, utc_now
from app.db.migration_v7 import (
    IDEMPOTENCY_COLLECTION,
    IDEMPOTENCY_INDEX,
    SCHEMA_KEY,
    SCHEMA_VERSION,
    SCHEMA_VERSION_COLLECTION,
)
from app.db.repository import Database
from app.modules.audit.models import AuditLogDocument, AuditMetadata, ResourceType
from app.modules.memberships.models import MembershipDocument, MembershipStatus
from app.modules.organizations.models import OrganizationDocument, OrganizationStatus
from app.modules.organizations.schemas import OrganizationCreate
from app.modules.roles.models import RoleDocument
from app.modules.roles.templates import DEFAULT_ROLE_TEMPLATES
from app.modules.users.models import OnboardingStatus, UserStatus


class OrganizationInitializationConflict(Exception):
    pass


def _payload_hash(data: OrganizationCreate) -> str:
    payload = data.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


async def initialize_organization(
    database: Database,
    *,
    principal_user: Any,
    data: OrganizationCreate,
    idempotency_key: str | None,
    request_id: str,
) -> OrganizationDocument:
    user = principal_user
    if (
        getattr(user, "status", None) is not UserStatus.ACTIVE
        or getattr(user, "deleted_at", None) is not None
        or getattr(user, "onboarding_status", None) is not OnboardingStatus.COMPLETED
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    try:
        schema = await database[SCHEMA_VERSION_COLLECTION].find_one(
            {"_id": SCHEMA_KEY}, {"version": 1}
        )
        collections = set(await database.list_collection_names())
        indexes = (
            await database[IDEMPOTENCY_COLLECTION].index_information()
            if IDEMPOTENCY_COLLECTION in collections
            else {}
        )
    except PyMongoError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Organization creation schema is unavailable",
        ) from None
    schema_version = schema.get("version") if schema is not None else None
    if (
        schema is None
        or not isinstance(schema_version, int)
        or schema_version < SCHEMA_VERSION
        or IDEMPOTENCY_COLLECTION not in collections
        or IDEMPOTENCY_INDEX not in indexes
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Organization creation schema is unavailable",
        )

    client = getattr(database, "client", None)
    start_session = getattr(client, "start_session", None)
    if start_session is None or not callable(start_session):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Organization creation transactions are unavailable",
        )

    now = utc_now()
    payload_hash = _payload_hash(data)

    async def _initialize(txn_session: AsyncClientSession) -> ObjectId:
        if idempotency_key is not None:
            existing = await database["organization_creation_requests"].find_one(
                {"actor_user_id": user.id, "idempotency_key": idempotency_key},
                session=txn_session,
            )
            if existing is not None:
                if existing.get("payload_hash") != payload_hash:
                    raise OrganizationInitializationConflict
                return cast(ObjectId, existing["organization_id"])

        organization = OrganizationDocument(
            name=data.name,
            legal_name=data.legal_name,
            slug=data.slug,
            industry=data.industry,
            business_email=data.business_email,
            business_phone=data.business_phone,
            website=data.website,
            country=data.country,
            timezone=data.timezone,
            status=OrganizationStatus.ACTIVE,
            created_by=user.id,
            created_at=now,
            updated_at=now,
        )
        await database["organizations"].insert_one(
            organization.to_bson(), session=txn_session
        )

        owner_role_id: MongoObjectId | None = None
        for template in DEFAULT_ROLE_TEMPLATES:
            role = RoleDocument(
                organization_id=organization.id,
                name=template.name.value,
                normalized_name=template.name.value.casefold(),
                description=template.description,
                permissions=frozenset(template.permissions),
                is_system_role=True,
                created_at=now,
                updated_at=now,
            )
            await database["roles"].insert_one(role.to_bson(), session=txn_session)
            if template.name.value == "Owner":
                owner_role_id = role.id

        if owner_role_id is None:
            raise RuntimeError("Owner role template was not initialized")

        membership = MembershipDocument(
            organization_id=organization.id,
            user_id=user.id,
            role_id=owner_role_id,
            status=MembershipStatus.ACTIVE,
            joined_at=now,
            created_at=now,
            updated_at=now,
        )
        await database["memberships"].insert_one(
            membership.to_bson(), session=txn_session
        )

        audit = AuditLogDocument(
            organization_id=organization.id,
            actor_user_id=user.id,
            action="organization.created",
            resource_type=ResourceType.ORGANIZATION,
            resource_id=organization.id,
            request_id=request_id,
            sanitized_metadata=AuditMetadata(source="api", result="success"),
            created_at=now,
        )
        await database["audit_logs"].insert_one(audit.to_bson(), session=txn_session)

        if idempotency_key is not None:
            await database["organization_creation_requests"].insert_one(
                {
                    "_id": ObjectId(),
                    "actor_user_id": user.id,
                    "idempotency_key": idempotency_key,
                    "payload_hash": payload_hash,
                    "organization_id": organization.id,
                    "created_at": now,
                },
                session=txn_session,
            )
        return organization.id

    try:
        async with start_session() as session:
            organization_id = await session.with_transaction(_initialize)
    except OrganizationInitializationConflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency key was used with a different request",
        ) from None
    except OperationFailure as exc:
        if exc.code == 20:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Organization creation transactions are unavailable",
            ) from None
        raise
    except DuplicateKeyError:
        if idempotency_key is not None:
            existing = await database[IDEMPOTENCY_COLLECTION].find_one(
                {"actor_user_id": user.id, "idempotency_key": idempotency_key}
            )
            if existing is not None and existing.get("payload_hash") == payload_hash:
                organization_id = cast(ObjectId, existing["organization_id"])
            elif existing is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key was used with a different request",
                ) from None
            else:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Organization already exists",
                ) from None
        else:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Organization already exists",
            ) from None

    organization = await database["organizations"].find_one(
        {"_id": organization_id, "deleted_at": None}
    )
    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Organization initialization did not persist",
        )
    return OrganizationDocument.model_validate(organization)
