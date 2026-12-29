from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, utc_now
from app.db.exceptions import InvalidReferenceError
from app.db.repository import (
    Database,
    find_document,
    insert_document,
    list_documents,
    require_active_organization,
    require_active_user,
)
from app.db.tenant import OrganizationContext
from app.modules.audit.models import AuditLogDocument, ResourceType
from app.modules.audit.schemas import AuditLogCreate


class AuditLogRepository:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._collection = database["audit_logs"]

    async def append(
        self,
        context: OrganizationContext,
        data: AuditLogCreate,
        *,
        session: AsyncClientSession | None = None,
    ) -> AuditLogDocument:
        await require_active_organization(self._database, context.organization_id)
        await require_active_user(self._database, context.actor_user_id)
        if data.resource_type is ResourceType.ORGANIZATION:
            if data.resource_id != context.organization_id:
                raise InvalidReferenceError
            resource_query: dict[str, object] = {
                "_id": data.resource_id,
                "deleted_at": None,
            }
            resource_collection = "organizations"
        elif data.resource_type in {ResourceType.MEMBERSHIP, ResourceType.ROLE}:
            resource_query = {
                "_id": data.resource_id,
                "organization_id": context.organization_id,
            }
            resource_collection = (
                "memberships"
                if data.resource_type is ResourceType.MEMBERSHIP
                else "roles"
            )
        else:
            resource_query = {"_id": data.resource_id, "deleted_at": None}
            resource_collection = "users"
        resource = await self._database[resource_collection].find_one(
            resource_query, {"_id": 1}
        )
        if resource is None:
            raise InvalidReferenceError
        document = AuditLogDocument(
            organization_id=context.organization_id,
            actor_user_id=context.actor_user_id,
            action=data.action,
            resource_type=data.resource_type,
            resource_id=data.resource_id,
            request_id=data.request_id,
            sanitized_metadata=data.sanitized_metadata,
            created_at=utc_now(),
        )
        return await insert_document(
            self._collection, document, "Audit log", session=session
        )

    async def get(
        self, context: OrganizationContext, audit_id: MongoObjectId
    ) -> AuditLogDocument | None:
        return await find_document(
            self._collection,
            {
                "_id": audit_id,
                "organization_id": context.organization_id,
            },
            AuditLogDocument,
        )

    async def list(
        self,
        context: OrganizationContext,
        *,
        actor_user_id: MongoObjectId | None = None,
        limit: int = 100,
    ) -> list[AuditLogDocument]:
        query: dict[str, object] = {"organization_id": context.organization_id}
        if actor_user_id is not None:
            query["actor_user_id"] = actor_user_id
        return await list_documents(
            self._collection,
            query,
            AuditLogDocument,
            [("created_at", -1)],
            limit,
        )
