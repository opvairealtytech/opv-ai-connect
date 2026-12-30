import secrets
from datetime import datetime, timedelta
from typing import Annotated, TypedDict, cast

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, utc_now
from app.db.dependencies import get_database
from app.db.repository import Database
from app.modules.auth.authorization import (
    AuthorizedOrganizationPrincipal,
    parse_organization_id,
    require_permission,
)
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.auth.dependencies import get_completed_principal
from app.modules.auth.service import AuthPrincipal
from app.modules.memberships.invitation_service import (
    accept_invitation,
    audit,
    authority,
    create_invitation,
    invitation_token_digest,
    transaction,
)
from app.modules.memberships.invitations_models import (
    InvitationOutboxDocument,
    InvitationOutboxStatus,
    InvitationStatus,
    OrganizationInvitationDocument,
)
from app.modules.memberships.invitations_schemas import (
    InvitationAccept,
    InvitationCreate,
    InvitationResponse,
    MemberRoleUpdate,
)
from app.modules.memberships.models import MembershipDocument, MembershipStatus
from app.modules.notifications.email_templates import (
    encode_email_payload,
    invitation_acceptance_url,
    invitation_email,
)
from app.modules.organizations.models import OrganizationStatus

router = APIRouter(prefix="/organizations", tags=["Organization members"])


class MemberView(TypedDict):
    id: str
    user_id: str
    role_id: str
    status: str


class RoleView(TypedDict):
    id: str
    name: str
    permissions: list[str]


class AcceptedInvitation(TypedDict):
    id: str
    status: str


class TeamResult(TypedDict):
    status: str


def _path_object_id(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise HTTPException(403, "Forbidden")
    return ObjectId(value)


def _invitation_cipher(request: Request) -> OtpDeliveryCipher:
    key = request.app.state.settings.auth_delivery_encryption_key
    if key is None:
        raise HTTPException(503, "Invitation delivery is unavailable")
    return OtpDeliveryCipher(key)


@router.post("/{organization_id}/invitations", response_model=InvitationResponse)
async def invite_member(
    data: InvitationCreate,
    request: Request,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.invite"))
    ],
    database: Annotated[Database, Depends(get_database)],
) -> OrganizationInvitationDocument:
    cipher = _invitation_cipher(request)
    now = utc_now()
    delivery_id = secrets.token_urlsafe(24)
    recipient = cipher.encrypt(
        kind="identity",
        challenge_id=delivery_id,
        channel="email",
        purpose="organization_invitation_recipient",
        value=str(data.email),
    )
    token = secrets.token_urlsafe(32)
    invitation_id = ObjectId()
    origin = (
        request.app.state.settings.cors_origins[0]
        if request.app.state.settings.cors_origins
        else "http://127.0.0.1:5173"
    )
    link = invitation_acceptance_url(
        origin=origin,
        organization_id=str(authorized.organization.id),
        invitation_id=str(invitation_id),
        token=token,
    )
    email = invitation_email(
        link=link,
        expires_at=now + timedelta(days=7),
        support_email=request.app.state.settings.transactional_support_email,
    )
    message = cipher.encrypt(
        kind="identity",
        challenge_id=delivery_id,
        channel="email",
        purpose="organization_invitation_message",
        value=encode_email_payload(
            email,
            event="organization_invitation",
            metadata={"token": token, "link": link},
        ),
    )
    invitation = await create_invitation(
        database,
        organization_id=authorized.organization.id,
        actor_user_id=authorized.principal.user.id,
        email=str(data.email),
        role_id=data.role_id,
        encrypted_recipient=recipient,
        cipher_message=message,
        token=token,
        delivery_id=delivery_id,
        now=now,
        invitation_id=invitation_id,
    )
    return invitation


@router.get("/{organization_id}/invitations", response_model=list[InvitationResponse])
async def pending_invitations(
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.read"))
    ],
    database: Annotated[Database, Depends(get_database)],
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrganizationInvitationDocument]:
    cursor = database["organization_invitations"].find(
        {
            "organization_id": authorized.organization.id,
            "status": InvitationStatus.PENDING.value,
            "expires_at": {"$gt": utc_now()},
        }
    )
    return [
        OrganizationInvitationDocument.model_validate(document)
        async for document in cursor.sort("_id", 1).skip(offset).limit(limit)
    ]


@router.post(
    "/{organization_id}/invitations/{invitation_id}/accept",
    responses={410: {"description": "Invitation expired"}},
    response_model=AcceptedInvitation,
)
async def accept_member_invitation(
    organization_id: Annotated[MongoObjectId, Depends(parse_organization_id)],
    invitation_id: str,
    data: InvitationAccept,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_completed_principal)],
    database: Annotated[Database, Depends(get_database)],
) -> dict[str, object]:
    invitation_id_object = _path_object_id(invitation_id)
    invitation = await database["organization_invitations"].find_one(
        {"_id": invitation_id_object, "organization_id": organization_id}
    )
    if invitation is None:
        raise HTTPException(404, "Invitation not found")
    document = OrganizationInvitationDocument.model_validate(invitation)
    if principal.user.email.casefold() != document.normalized_email:
        raise HTTPException(403, "Invitation is for another account")
    if principal.user.email_verified_at is None:
        raise HTTPException(403, "Email verification required")
    organization = await database["organizations"].find_one(
        {"_id": organization_id, "status": OrganizationStatus.ACTIVE.value}
    )
    if organization is None:
        raise HTTPException(403, "Organization unavailable")
    accepted = await accept_invitation(
        database,
        invitation=document,
        token=data.token,
        user_id=principal.user.id,
        now=utc_now(),
    )
    return {"id": str(accepted.id), "status": accepted.status.value}


@router.post("/{organization_id}/invitations/{invitation_id}/resend")
async def resend_invitation(
    request: Request,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.invite"))
    ],
    invitation_id: str,
    database: Annotated[Database, Depends(get_database)],
) -> TeamResult:
    invitation_id_object = _path_object_id(invitation_id)
    invitation = await database["organization_invitations"].find_one(
        {"_id": invitation_id_object, "organization_id": authorized.organization.id}
    )
    if invitation is None:
        raise HTTPException(404, "Invitation not found")
    now = utc_now()
    resend_count = cast(int, invitation["resend_count"])
    last_sent_at = cast(datetime, invitation["last_sent_at"])
    if resend_count >= 5:
        raise HTTPException(429, "Invitation resend limit reached")
    if now - last_sent_at < timedelta(seconds=60):
        raise HTTPException(429, "Invitation resend cooldown active")
    cipher = _invitation_cipher(request)
    token = secrets.token_urlsafe(32)
    delivery_id = secrets.token_urlsafe(24)
    origin = (
        request.app.state.settings.cors_origins[0]
        if request.app.state.settings.cors_origins
        else "http://127.0.0.1:5173"
    )
    link = invitation_acceptance_url(
        origin=origin,
        organization_id=str(authorized.organization.id),
        invitation_id=str(invitation_id_object),
        token=token,
    )
    email = invitation_email(
        link=link,
        expires_at=cast(datetime, invitation["expires_at"]),
        support_email=request.app.state.settings.transactional_support_email,
    )
    recipient = cipher.encrypt(
        kind="identity",
        challenge_id=delivery_id,
        channel="email",
        purpose="organization_invitation_recipient",
        value=cast(str, invitation["email"]),
    )
    message = cipher.encrypt(
        kind="identity",
        challenge_id=delivery_id,
        channel="email",
        purpose="organization_invitation_message",
        value=encode_email_payload(
            email,
            event="organization_invitation",
            metadata={"token": token, "link": link},
        ),
    )
    outbox = InvitationOutboxDocument(
        invited_by=cast(MongoObjectId, invitation["invited_by"]),
        generation=resend_count + 1,
        invitation_id=invitation_id_object,
        organization_id=authorized.organization.id,
        delivery_id=delivery_id,
        encrypted_recipient=recipient,
        encrypted_message=message,
        status=InvitationOutboxStatus.PENDING,
        available_at=now,
        expires_at=cast(datetime, invitation["expires_at"]),
        created_at=now,
        updated_at=now,
    )
    org = authorized.organization.id
    actor = authorized.principal.user.id

    async def apply(session: AsyncClientSession) -> None:
        live = OrganizationInvitationDocument.model_validate(invitation)
        for user in {live.invited_by, actor}:
            await authority(
                database,
                session,
                org,
                user,
                "members.invite",
                live.role_id,
                expected_digest=live.role_digest,
            )
        result = await database["organization_invitations"].update_one(
            {
                "_id": invitation_id_object,
                "organization_id": org,
                "status": "pending",
                "expires_at": {"$gt": utc_now()},
                "resend_count": resend_count,
                "last_sent_at": last_sent_at,
                "token_digest": live.token_digest,
                "role_id": live.role_id,
                "role_digest": live.role_digest,
                "invited_by": live.invited_by,
                "email": live.email,
            },
            {
                "$set": {
                    "token_digest": invitation_token_digest(token),
                    "last_sent_at": now,
                    "updated_at": now,
                },
                "$inc": {"resend_count": 1},
            },
            session=session,
        )
        if not result.matched_count:
            raise HTTPException(409, "Invitation unavailable")
        await database["organization_invitation_outbox"].insert_one(
            outbox.to_bson(), session=session
        )
        await audit(database, session, org, actor, "invitation_resent")

    await transaction(database, apply)
    return {"status": "resent"}


@router.post("/{organization_id}/invitations/{invitation_id}/cancel")
async def cancel_invitation(
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.manage"))
    ],
    invitation_id: str,
    database: Annotated[Database, Depends(get_database)],
) -> TeamResult:
    invitation_id_object = _path_object_id(invitation_id)
    org = authorized.organization.id
    actor = authorized.principal.user.id

    async def apply(session: AsyncClientSession) -> None:
        await authority(database, session, org, actor, "members.manage")
        now = utc_now()
        result = await database["organization_invitations"].update_one(
            {"_id": invitation_id_object, "organization_id": org, "status": "pending"},
            {"$set": {"status": "cancelled", "cancelled_at": now, "updated_at": now}},
            session=session,
        )
        if not result.matched_count:
            raise HTTPException(404, "Pending invitation not found")
        await audit(database, session, org, actor, "invitation_cancelled")

    await transaction(database, apply)
    return {"status": "cancelled"}


@router.get("/{organization_id}/members", response_model=list[MemberView])
async def list_members(
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.read"))
    ],
    database: Annotated[Database, Depends(get_database)],
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict[str, object]]:
    cursor = database["memberships"].find(
        {"organization_id": authorized.organization.id}
    )
    return [
        {
            "id": str(document["_id"]),
            "user_id": str(document["user_id"]),
            "role_id": str(document["role_id"]),
            "status": document["status"],
        }
        async for document in cursor.sort("_id", 1).skip(offset).limit(limit)
    ]


@router.patch("/{organization_id}/members/{membership_id}")
async def update_member_role(
    membership_id: str,
    data: MemberRoleUpdate,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.manage"))
    ],
    database: Annotated[Database, Depends(get_database)],
) -> TeamResult:
    return await _change_member(
        database, authorized, _path_object_id(membership_id), role_id=data.role_id
    )


@router.post("/{organization_id}/members/{membership_id}/suspend")
async def suspend_member(
    membership_id: str,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.manage"))
    ],
    database: Annotated[Database, Depends(get_database)],
) -> TeamResult:
    return await _change_member(
        database, authorized, _path_object_id(membership_id), MembershipStatus.SUSPENDED
    )


@router.post("/{organization_id}/members/{membership_id}/reactivate")
async def reactivate_member(
    membership_id: str,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.manage"))
    ],
    database: Annotated[Database, Depends(get_database)],
) -> TeamResult:
    return await _change_member(
        database, authorized, _path_object_id(membership_id), MembershipStatus.ACTIVE
    )


@router.post("/{organization_id}/members/{membership_id}/remove")
async def remove_member(
    membership_id: str,
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("members.manage"))
    ],
    database: Annotated[Database, Depends(get_database)],
) -> TeamResult:
    return await _change_member(
        database, authorized, _path_object_id(membership_id), MembershipStatus.REMOVED
    )


async def _change_member(
    database: Database,
    authorized: AuthorizedOrganizationPrincipal,
    membership_id: MongoObjectId,
    status: MembershipStatus | None = None,
    *,
    role_id: MongoObjectId | None = None,
) -> TeamResult:
    org = authorized.organization.id
    actor = authorized.principal.user.id
    action = status.value if status else "updated"

    async def apply(session: AsyncClientSession) -> None:
        query = {"_id": membership_id, "organization_id": org}
        raw = await database["memberships"].find_one(query, session=session)
        if not raw:
            raise HTTPException(404, "Member not found")
        member = MembershipDocument.model_validate(raw)
        if member.user_id == actor or member.status == MembershipStatus.REMOVED:
            raise HTTPException(403, "Forbidden")
        await authority(
            database,
            session,
            org,
            actor,
            "members.manage",
            member.role_id,
            *([role_id] if role_id else []),
        )
        if (
            status is MembershipStatus.ACTIVE
            and member.status is not MembershipStatus.SUSPENDED
        ):
            raise HTTPException(409, "Membership is not suspended")
        change = {"status": action} if status else {"role_id": role_id}
        result = await database["memberships"].update_one(
            {**query, "role_id": member.role_id, "status": member.status.value},
            {"$set": {**change, "updated_at": utc_now()}},
            session=session,
        )
        if not result.matched_count:
            raise HTTPException(409, "Membership changed")
        await audit(database, session, org, actor, "member_" + action)

    await transaction(database, apply)
    return {"status": action}


@router.get("/{organization_id}/roles", response_model=list[RoleView])
async def list_roles(
    authorized: Annotated[
        AuthorizedOrganizationPrincipal, Depends(require_permission("roles.read"))
    ],
    database: Annotated[Database, Depends(get_database)],
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict[str, object]]:
    cursor = database["roles"].find({"organization_id": authorized.organization.id})
    return [
        {
            "id": str(document["_id"]),
            "name": document["name"],
            "permissions": list(cast(list[str], document["permissions"])),
        }
        async for document in cursor.sort("_id", 1).skip(offset).limit(limit)
    ]
