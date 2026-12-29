from app.db.base import MongoObjectId, utc_now
from app.db.exceptions import InvalidReferenceError
from app.db.repository import (
    Database,
    find_document,
    insert_document,
    list_documents,
    require_active_organization,
    require_active_user,
    update_document,
)
from app.db.tenant import OrganizationContext
from app.modules.memberships.models import MembershipDocument, MembershipStatus
from app.modules.memberships.schemas import MembershipCreate, MembershipUpdate


class MembershipRepository:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._collection = database["memberships"]

    async def create(
        self, context: OrganizationContext, data: MembershipCreate
    ) -> MembershipDocument:
        await require_active_organization(self._database, context.organization_id)
        await require_active_user(self._database, context.actor_user_id)
        await require_active_user(self._database, data.user_id)
        role = await self._database["roles"].find_one(
            {
                "_id": data.role_id,
                "organization_id": context.organization_id,
            },
            {"_id": 1},
        )
        if role is None:
            raise InvalidReferenceError

        now = utc_now()
        document = MembershipDocument(
            organization_id=context.organization_id,
            user_id=data.user_id,
            role_id=data.role_id,
            status=MembershipStatus.INVITED,
            invited_by=context.actor_user_id,
            joined_at=None,
            created_at=now,
            updated_at=now,
        )
        return await insert_document(self._collection, document, "Membership")

    async def get(
        self, context: OrganizationContext, membership_id: MongoObjectId
    ) -> MembershipDocument | None:
        return await find_document(
            self._collection,
            {
                "_id": membership_id,
                "organization_id": context.organization_id,
            },
            MembershipDocument,
        )

    async def get_for_user(
        self, context: OrganizationContext, user_id: MongoObjectId
    ) -> MembershipDocument | None:
        return await find_document(
            self._collection,
            {
                "organization_id": context.organization_id,
                "user_id": user_id,
            },
            MembershipDocument,
        )

    async def list(
        self,
        context: OrganizationContext,
        *,
        status: MembershipStatus | None = None,
        limit: int = 100,
    ) -> list[MembershipDocument]:
        query: dict[str, object] = {"organization_id": context.organization_id}
        if status is not None:
            query["status"] = status.value
        return await list_documents(
            self._collection,
            query,
            MembershipDocument,
            [("created_at", -1)],
            limit,
        )

    async def update(
        self,
        context: OrganizationContext,
        membership_id: MongoObjectId,
        data: MembershipUpdate,
    ) -> MembershipDocument | None:
        await require_active_user(self._database, context.actor_user_id)
        await require_active_organization(self._database, context.organization_id)
        query = {
            "_id": membership_id,
            "organization_id": context.organization_id,
        }
        existing = await find_document(self._collection, query, MembershipDocument)
        if existing is None:
            return None

        changes = data.model_dump(mode="python", exclude_unset=True)
        if "role_id" in changes:
            role = await self._database["roles"].find_one(
                {
                    "_id": changes["role_id"],
                    "organization_id": context.organization_id,
                },
                {"_id": 1},
            )
            if role is None:
                raise InvalidReferenceError
        if changes.get("status") == MembershipStatus.ACTIVE:
            changes["joined_at"] = existing.joined_at or utc_now()
        changes["updated_at"] = utc_now()
        return await update_document(
            self._collection,
            query,
            changes,
            MembershipDocument,
            "Membership",
        )
