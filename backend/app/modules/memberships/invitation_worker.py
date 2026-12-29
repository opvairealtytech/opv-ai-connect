import asyncio
import secrets
from datetime import timedelta

from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import utc_now
from app.db.repository import Database
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.memberships.invitation_service import (
    audit,
    authority,
    invitation_token_digest,
    transaction,
)
from app.modules.memberships.invitations_models import (
    InvitationOutboxDocument,
    OrganizationInvitationDocument,
)
from app.modules.notifications.providers import NotificationProvider


class InvitationWorker:
    def __init__(
        self,
        database: Database,
        cipher: OtpDeliveryCipher,
        provider: NotificationProvider,
        *,
        frontend_origin: str = "http://127.0.0.1:5173",
    ) -> None:
        self._db = database
        self._collection = database["organization_invitation_outbox"]
        self._cipher = cipher
        self._provider = provider
        self._frontend_origin = frontend_origin

    async def process_once(self) -> bool:
        now = utc_now()
        lease = secrets.token_hex(24)
        document = await self._collection.find_one_and_update(
            {
                "$or": [
                    {"status": "pending", "available_at": {"$lte": now}},
                    {"status": "processing", "lease_until": {"$lte": now}},
                ]
            },
            {
                "$set": {
                    "status": "processing",
                    "lease_until": now + timedelta(minutes=5),
                    "lease_token": lease,
                    "updated_at": now,
                },
                "$inc": {"attempts": 1},
            },
            sort=[("available_at", 1)],
            return_document=ReturnDocument.AFTER,
        )
        if not document:
            return False
        job = InvitationOutboxDocument.model_validate(document)
        fence = {"_id": job.id, "lease_token": lease, "status": "processing"}
        raw = await self._db["organization_invitations"].find_one(
            {"_id": job.invitation_id, "organization_id": job.organization_id}
        )
        invitation = OrganizationInvitationDocument.model_validate(raw) if raw else None
        outcome = "failed"
        if (
            invitation
            and job.invited_by == invitation.invited_by
            and job.attempts <= 5
            and job.expires_at > utc_now()
            and invitation.status == "pending"
            and invitation.resend_count == job.generation
            and invitation.expires_at > utc_now()
        ):
            try:
                await authority(
                    self._db,
                    None,
                    job.organization_id,
                    invitation.invited_by,
                    "members.invite",
                    invitation.role_id,
                    expected_digest=invitation.role_digest,
                )
            except HTTPException:
                pass
            else:
                outcome = await self._deliver(job, invitation)

        async def finish(session: AsyncClientSession) -> None:
            finished = utc_now()
            changes: dict[str, object] = {
                "status": outcome,
                "attempts": min(job.attempts, 5),
                "updated_at": finished,
                "lease_until": None,
                "lease_token": None,
            }
            if outcome == "pending":
                changes["available_at"] = finished + timedelta(
                    seconds=30 * 2 ** (job.attempts - 1)
                )
            else:
                changes.update(encrypted_message="", encrypted_recipient="")
            result = await self._collection.update_one(
                {**fence, "lease_until": {"$gt": finished}},
                {"$set": changes},
                session=session,
            )
            if result.matched_count:
                await audit(
                    self._db,
                    session,
                    job.organization_id,
                    job.invited_by,
                    "invitation_delivery_" + outcome,
                    worker=True,
                    success=outcome == "sent",
                )

        await transaction(self._db, finish)
        return True

    async def _deliver(
        self, job: InvitationOutboxDocument, invitation: OrganizationInvitationDocument
    ) -> str:
        def decrypt(value: str, purpose: str) -> str:
            return self._cipher.decrypt(
                value,
                kind="identity",
                challenge_id=job.delivery_id,
                channel="email",
                purpose="organization_invitation_" + purpose,
            )

        try:
            recipient = decrypt(job.encrypted_recipient, "recipient")
            message = decrypt(job.encrypted_message, "message")
        except Exception:
            return "failed"
        prefix = "Organization invitation token: "
        if (
            recipient.casefold() != invitation.normalized_email
            or not message.startswith(prefix)
            or invitation_token_digest(message[len(prefix) :])
            != invitation.token_digest
        ):
            return "failed"
        if not await self._collection.find_one(
            {
                "_id": job.id,
                "status": "processing",
                "lease_token": job.lease_token,
                "lease_until": {"$gt": utc_now() + timedelta(seconds=30)},
            }
        ):
            return "failed"
        if (
            not await self._db["organization_invitations"].find_one(
                {
                    "_id": invitation.id,
                    "organization_id": job.organization_id,
                    "status": "pending",
                    "resend_count": job.generation,
                    "token_digest": invitation.token_digest,
                    "expires_at": {"$gt": utc_now()},
                    "role_id": invitation.role_id,
                    "role_digest": invitation.role_digest,
                    "invited_by": invitation.invited_by,
                    "normalized_email": invitation.normalized_email,
                }
            )
            or job.expires_at <= utc_now()
        ):
            return "failed"
        # Fragments stay out of the HTTP request target and server access logs.
        message = (
            f"{self._frontend_origin}/accept-invitation#organization_id={job.organization_id}"
            f"&invitation_id={invitation.id}&token={message[len(prefix) :]}"
        )
        try:
            async with asyncio.timeout(30):
                await self._provider.send(
                    "email", recipient, message, idempotency_key=job.delivery_id
                )
        except Exception:
            return "pending" if job.attempts < 5 else "failed"
        return "sent"
