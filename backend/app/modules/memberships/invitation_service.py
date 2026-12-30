from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import cast

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError, OperationFailure

from app.core.logging import current_request_id
from app.db.base import utc_now
from app.db.repository import Database
from app.modules.audit.models import AuditLogDocument, AuditMetadata, ResourceType
from app.modules.memberships.invitations_models import (
    InvitationOutboxDocument,
    InvitationOutboxStatus,
    InvitationStatus,
    OrganizationInvitationDocument,
)
from app.modules.memberships.models import MembershipDocument, MembershipStatus
from app.modules.roles.models import RoleDocument


def invitation_token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def transaction[T](
    database: Database, apply: Callable[[AsyncClientSession], Awaitable[T]]
) -> T:
    try:
        async with database.client.start_session() as session:
            return await session.with_transaction(apply)
    except DuplicateKeyError:
        raise HTTPException(409, "Conflicting invitation or membership") from None
    except OperationFailure as exc:
        if exc.code == 20:
            raise HTTPException(503, "Transactions unavailable") from None
        raise


async def audit(
    database: Database,
    session: AsyncClientSession,
    org: ObjectId,
    actor: ObjectId,
    action: str,
    *,
    worker: bool = False,
    success: bool = True,
) -> None:
    event = AuditLogDocument(
        organization_id=org,
        actor_user_id=actor,
        action="organization." + action,
        resource_type=ResourceType.ORGANIZATION,
        resource_id=org,
        request_id=current_request_id.get() or secrets.token_hex(16),
        sanitized_metadata=AuditMetadata(
            source="worker" if worker else "api",
            result="success" if success else "failure",
        ),
    )
    await database["audit_logs"].insert_one(event.to_bson(), session=session)


ACTIVE_USER = {"status": "active", "deleted_at": None, "onboarding_status": "completed"}


async def authority(
    database: Database,
    session: AsyncClientSession | None,
    org: ObjectId,
    actor: ObjectId,
    permission: str,
    *roles: ObjectId,
    expected_digest: str | None = None,
) -> list[str]:
    if not await database["organizations"].find_one(
        {"_id": org, "status": "active", "deleted_at": None}, session=session
    ) or not await database["users"].find_one(
        {"_id": actor, **ACTIVE_USER}, session=session
    ):
        raise HTTPException(403, "Forbidden")
    membership = await database["memberships"].find_one(
        {"organization_id": org, "user_id": actor, "status": "active"}, session=session
    )
    if not membership:
        raise HTTPException(403, "Forbidden")

    async def load(role_id: object) -> RoleDocument:
        raw = await database["roles"].find_one(
            {"organization_id": org, "_id": role_id}, session=session
        )
        if not raw:
            raise HTTPException(403, "Role unavailable")
        return RoleDocument.model_validate(raw)

    current = await load(membership["role_id"])
    if permission not in current.permissions:
        raise HTTPException(403, "Forbidden")
    digests = []
    for role_id in roles:
        role = await load(role_id)
        definition = json.dumps(
            [str(role.id), role.normalized_name, sorted(role.permissions)]
        )
        digest = hashlib.sha256(definition.encode()).hexdigest()
        digests.append(digest)
        if (
            (expected_digest is not None and expected_digest != digest)
            or role.normalized_name == "owner"
            or not role.permissions <= current.permissions
        ):
            raise HTTPException(403, "Forbidden")
    return digests


async def create_invitation(
    database: Database,
    *,
    organization_id: ObjectId,
    actor_user_id: ObjectId,
    email: str,
    role_id: ObjectId,
    encrypted_recipient: str,
    cipher_message: str,
    token: str,
    delivery_id: str,
    now: datetime,
    invitation_id: ObjectId | None = None,
) -> OrganizationInvitationDocument:
    async def apply(session: AsyncClientSession) -> OrganizationInvitationDocument:
        [digest] = await authority(
            database, session, organization_id, actor_user_id, "members.invite", role_id
        )
        invitation = OrganizationInvitationDocument(
            id=invitation_id or ObjectId(),
            organization_id=organization_id,
            email=email,
            normalized_email=email.casefold(),
            role_digest=digest,
            role_id=role_id,
            invited_by=actor_user_id,
            token_digest=invitation_token_digest(token),
            status=InvitationStatus.PENDING,
            expires_at=now + timedelta(days=7),
            resend_count=0,
            last_sent_at=now,
            created_at=now,
            updated_at=now,
        )
        outbox = InvitationOutboxDocument(
            invited_by=actor_user_id,
            generation=0,
            invitation_id=invitation.id,
            organization_id=organization_id,
            delivery_id=delivery_id,
            channel="email",
            encrypted_recipient=encrypted_recipient,
            encrypted_message=cipher_message,
            status=InvitationOutboxStatus.PENDING,
            attempts=0,
            available_at=now,
            expires_at=now + timedelta(days=7),
            created_at=now,
            updated_at=now,
        )

        await database["organization_invitations"].update_one(
            {
                "organization_id": organization_id,
                "normalized_email": email.casefold(),
                "status": "pending",
                "expires_at": {"$lte": now},
            },
            {"$set": {"status": "expired", "updated_at": now}},
            session=session,
        )
        existing = await database["organization_invitations"].find_one(
            {
                "organization_id": organization_id,
                "normalized_email": email.casefold(),
                "status": InvitationStatus.PENDING.value,
            },
            session=session,
        )
        if existing is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Pending invitation exists")
        await database["organization_invitations"].insert_one(
            invitation.to_bson(), session=session
        )
        await database["organization_invitation_outbox"].insert_one(
            outbox.to_bson(), session=session
        )

        await audit(
            database, session, organization_id, actor_user_id, "invitation_created"
        )

        return invitation

    return await transaction(database, apply)


async def accept_invitation(
    database: Database,
    *,
    invitation: OrganizationInvitationDocument,
    token: str,
    user_id: ObjectId,
    now: datetime,
) -> OrganizationInvitationDocument:
    async def apply(session: AsyncClientSession) -> OrganizationInvitationDocument:
        current = await database["organization_invitations"].find_one(
            {"_id": invitation.id, "organization_id": invitation.organization_id},
            session=session,
        )
        if current is None:
            raise HTTPException(404, "Invitation not found")
        if current["status"] != InvitationStatus.PENDING.value:
            raise HTTPException(409, "Invitation is no longer pending")
        live = OrganizationInvitationDocument.model_validate(current)
        if live.expires_at <= max(now, utc_now()):
            raise HTTPException(410, "Invitation has expired")
        if current["token_digest"] != invitation_token_digest(token):
            raise HTTPException(403, "Invalid invitation token")
        if (
            live.role_id != invitation.role_id
            or live.invited_by != invitation.invited_by
        ):
            raise HTTPException(403, "Invalid invitation")
        await authority(
            database,
            session,
            live.organization_id,
            live.invited_by,
            "members.invite",
            live.role_id,
            expected_digest=live.role_digest,
        )
        user = await database["users"].find_one(
            {
                "_id": user_id,
                **ACTIVE_USER,
                "normalized_email": live.normalized_email,
                "email_verified_at": {"$type": "date"},
            },
            session=session,
        )
        if not user or str(user["email"]).casefold() != live.normalized_email:
            raise HTTPException(403, "Verified recipient required")
        membership = await database["memberships"].find_one(
            {
                "organization_id": invitation.organization_id,
                "user_id": user_id,
            },
            session=session,
        )
        if membership is not None:
            previous = MembershipDocument.model_validate(membership)
            if (
                membership["status"] != "removed"
                or previous.updated_at >= live.created_at
            ):
                raise HTTPException(409, "Membership already exists")
            await authority(
                database,
                session,
                live.organization_id,
                live.invited_by,
                "members.invite",
                previous.role_id,
            )
        updated = await database["organization_invitations"].update_one(
            {
                "_id": invitation.id,
                "organization_id": live.organization_id,
                "token_digest": live.token_digest,
                "resend_count": live.resend_count,
                "expires_at": {"$gt": utc_now()},
                "status": InvitationStatus.PENDING.value,
            },
            {
                "$set": {
                    "status": InvitationStatus.ACCEPTED.value,
                    "accepted_at": now,
                    "accepted_user_id": user_id,
                    "updated_at": now,
                }
            },
            session=session,
        )
        if not updated.matched_count:
            raise HTTPException(409, "Invitation unavailable")
        membership_doc = MembershipDocument(
            organization_id=invitation.organization_id,
            user_id=user_id,
            role_id=invitation.role_id,
            status=MembershipStatus.ACTIVE,
            joined_at=now,
            created_at=now,
            updated_at=now,
        )
        if membership is None:
            await database["memberships"].insert_one(
                membership_doc.to_bson(), session=session
            )
        else:
            result = await database["memberships"].update_one(
                {
                    "_id": membership["_id"],
                    "organization_id": live.organization_id,
                    "user_id": user_id,
                    "status": "removed",
                    "updated_at": {"$lt": live.created_at},
                },
                {
                    "$set": {
                        "status": "active",
                        "role_id": live.role_id,
                        "invited_by": live.invited_by,
                        "joined_at": now,
                        "updated_at": now,
                    }
                },
                session=session,
            )
            if not result.matched_count:
                raise HTTPException(409, "Membership changed")
        await audit(
            database, session, live.organization_id, user_id, "invitation_accepted"
        )
        raw = await database["organization_invitations"].find_one(
            {"_id": invitation.id, "organization_id": invitation.organization_id},
            session=session,
        )
        return OrganizationInvitationDocument.model_validate(
            cast(dict[str, object], raw)
        )

    return await transaction(database, apply)
