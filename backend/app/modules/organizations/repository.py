from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, utc_now
from app.db.repository import (
    Database,
    find_document,
    insert_document,
    require_active_user,
    update_document,
)
from app.db.tenant import OrganizationContext
from app.modules.organizations.models import (
    OrganizationDocument,
    OrganizationStatus,
)
from app.modules.organizations.schemas import OrganizationCreate, OrganizationUpdate


class OrganizationRepository:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._collection = database["organizations"]

    async def create(
        self, data: OrganizationCreate, actor_user_id: MongoObjectId
    ) -> OrganizationDocument:
        await require_active_user(self._database, actor_user_id)
        now = utc_now()
        document = OrganizationDocument(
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
            created_by=actor_user_id,
            created_at=now,
            updated_at=now,
        )
        return await insert_document(self._collection, document, "Organization")

    async def get(self, context: OrganizationContext) -> OrganizationDocument | None:
        return await find_document(
            self._collection,
            {"_id": context.organization_id, "deleted_at": None},
            OrganizationDocument,
        )

    async def update(
        self,
        context: OrganizationContext,
        data: OrganizationUpdate,
        *,
        session: AsyncClientSession | None = None,
    ) -> OrganizationDocument | None:
        await require_active_user(self._database, context.actor_user_id)
        changes = data.model_dump(mode="python", exclude_unset=True)
        changes["updated_at"] = utc_now()
        return await update_document(
            self._collection,
            {
                "_id": context.organization_id,
                "status": OrganizationStatus.ACTIVE.value,
                "deleted_at": None,
            },
            changes,
            OrganizationDocument,
            "Organization",
            session=session,
        )

    async def soft_delete(
        self, context: OrganizationContext
    ) -> OrganizationDocument | None:
        await require_active_user(self._database, context.actor_user_id)
        now = utc_now()
        return await update_document(
            self._collection,
            {
                "_id": context.organization_id,
                "status": OrganizationStatus.ACTIVE.value,
                "deleted_at": None,
            },
            {
                "status": OrganizationStatus.CLOSED.value,
                "deleted_at": now,
                "updated_at": now,
            },
            OrganizationDocument,
            "Organization",
        )
