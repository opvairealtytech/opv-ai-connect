from app.db.base import MongoObjectId, utc_now
from app.db.exceptions import ImmutableRecordError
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
from app.modules.roles.models import PermissionId, RoleDocument
from app.modules.roles.schemas import RoleCreate, RoleUpdate
from app.modules.roles.templates import RoleTemplate


class RoleRepository:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._collection = database["roles"]

    async def create(
        self, context: OrganizationContext, data: RoleCreate
    ) -> RoleDocument:
        return await self._create(
            context,
            name=data.name,
            description=data.description,
            permissions=data.permissions,
            is_system_role=False,
        )

    async def create_from_template(
        self, context: OrganizationContext, template: RoleTemplate
    ) -> RoleDocument:
        return await self._create(
            context,
            name=template.name.value,
            description=template.description,
            permissions=frozenset(template.permissions),
            is_system_role=True,
        )

    async def _create(
        self,
        context: OrganizationContext,
        *,
        name: str,
        description: str | None,
        permissions: frozenset[PermissionId],
        is_system_role: bool,
    ) -> RoleDocument:
        await require_active_user(self._database, context.actor_user_id)
        await require_active_organization(self._database, context.organization_id)
        now = utc_now()
        document = RoleDocument(
            organization_id=context.organization_id,
            name=name,
            normalized_name=name.casefold(),
            description=description,
            permissions=permissions,
            is_system_role=is_system_role,
            created_at=now,
            updated_at=now,
        )
        return await insert_document(self._collection, document, "Role")

    async def get(
        self, context: OrganizationContext, role_id: MongoObjectId
    ) -> RoleDocument | None:
        return await find_document(
            self._collection,
            {"_id": role_id, "organization_id": context.organization_id},
            RoleDocument,
        )

    async def list(
        self, context: OrganizationContext, *, limit: int = 100
    ) -> list[RoleDocument]:
        return await list_documents(
            self._collection,
            {"organization_id": context.organization_id},
            RoleDocument,
            [("normalized_name", 1)],
            limit,
        )

    async def update(
        self,
        context: OrganizationContext,
        role_id: MongoObjectId,
        data: RoleUpdate,
    ) -> RoleDocument | None:
        await require_active_user(self._database, context.actor_user_id)
        await require_active_organization(self._database, context.organization_id)
        existing = await find_document(
            self._collection,
            {"_id": role_id, "organization_id": context.organization_id},
            RoleDocument,
        )
        if existing is None:
            return None
        if existing.is_system_role:
            raise ImmutableRecordError
        changes = data.model_dump(mode="python", exclude_unset=True)
        if "name" in changes:
            changes["normalized_name"] = str(changes["name"]).casefold()
        changes["updated_at"] = utc_now()
        return await update_document(
            self._collection,
            {"_id": role_id, "organization_id": context.organization_id},
            changes,
            RoleDocument,
            "Role",
        )
