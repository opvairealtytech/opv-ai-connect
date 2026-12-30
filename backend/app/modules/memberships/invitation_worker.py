import re
import secrets
from datetime import timedelta

from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import utc_now
from app.db.repository import Database
from app.integrations.delivery import DeliveryOutcome, can_send, submit_with_reference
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
from app.modules.notifications.email_templates import (
    decode_email_payload,
    invitation_acceptance_url,
    invitation_email,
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
        support_email: str | None = None,
    ) -> None:
        self._db = database
        self._collection = database["organization_invitation_outbox"]
        self._cipher = cipher
        self._provider = provider
        self._frontend_origin = frontend_origin
        self._support_email = support_email

    async def process_once(self, *, delivery_id: str | None = None) -> bool:
        now = utc_now()
        lease = secrets.token_hex(24)
        query: dict[str, object] = {
            "$or": [
                {"status": "pending", "available_at": {"$lte": now}},
                {"status": "processing", "lease_until": {"$lte": now}},
            ]
        }
        if delivery_id is not None:
            query["delivery_id"] = delivery_id
            query["channel"] = "email"
        document = await self._collection.find_one_and_update(
            query,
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

    async def process_resend_once(self, delivery_id: str) -> bool:
        if re.fullmatch(r"[A-Za-z0-9_-]{32,64}", delivery_id) is None:
            return False
        return await self.process_once(delivery_id=delivery_id)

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
            stored_message = decrypt(job.encrypted_message, "message")
        except Exception:
            return "failed"
        prefix = "Organization invitation token: "
        if recipient.casefold() != invitation.normalized_email:
            return "failed"
        if stored_message.startswith(prefix):
            token = stored_message[len(prefix) :]
            link = invitation_acceptance_url(
                origin=self._frontend_origin,
                organization_id=str(job.organization_id),
                invitation_id=str(invitation.id),
                token=token,
            )
            email = invitation_email(
                link=link,
                expires_at=invitation.expires_at,
                support_email=self._support_email,
            )
        else:
            decoded = decode_email_payload(
                stored_message,
                event="organization_invitation",
                metadata_keys=frozenset({"token", "link"}),
            )
            if decoded is None:
                return "failed"
            email, metadata = decoded
            token = metadata["token"]
            link = metadata["link"]
        expected_link = invitation_acceptance_url(
            origin=self._frontend_origin,
            organization_id=str(job.organization_id),
            invitation_id=str(invitation.id),
            token=token,
        )
        if (
            invitation_token_digest(token) != invitation.token_digest
            or link != expected_link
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
        message = link
        if not await self._collection.find_one(
            {
                "_id": job.id,
                "status": "processing",
                "lease_token": job.lease_token,
                "expires_at": {"$gt": utc_now()},
                "lease_until": {"$gt": utc_now() + timedelta(seconds=30)},
            }
        ):
            return "failed"
        if not can_send(job.lease_until, min(job.expires_at, invitation.expires_at)):
            return "failed"
        outcome, provider_reference = await submit_with_reference(
            self._provider.send(
                "email",
                recipient,
                message,
                idempotency_key=job.delivery_id,
                email=email,
                logical_created_at=job.created_at,
                expires_at=min(job.expires_at, invitation.expires_at),
            ),
            sms=False,
        )
        if outcome is DeliveryOutcome.ACCEPTED:
            if provider_reference is not None:
                await self._collection.update_one(
                    {"_id": job.id, "lease_token": job.lease_token},
                    {
                        "$set": {
                            "provider_reference": str(provider_reference),
                            "provider_status": "accepted",
                            "provider_event_rank": 10,
                            "updated_at": utc_now(),
                        }
                    },
                )
            return "sent"
        return (
            "pending"
            if outcome is DeliveryOutcome.RETRYABLE and job.attempts < 5
            else "failed"
        )
