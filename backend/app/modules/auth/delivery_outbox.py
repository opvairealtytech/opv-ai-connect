import secrets
from datetime import datetime, timedelta

from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, UTCDateTime, utc_now
from app.db.repository import Database, insert_document
from app.integrations.resend_webhooks import ProviderEventOutcome
from app.modules.auth.models import (
    AuthOtpDeliveryDocument,
    OtpChannel,
    OtpDeliveryErrorCode,
    OtpDeliveryStage,
    OtpDeliveryStatus,
    OtpPurpose,
)


class AuthOtpDeliveryOutboxRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["auth_otp_delivery_outbox"]

    async def get_by_challenge(
        self,
        challenge_id: str,
    ) -> AuthOtpDeliveryDocument | None:
        raw = await self._collection.find_one({"challenge_id": challenge_id})
        return AuthOtpDeliveryDocument.model_validate(raw) if raw is not None else None

    async def create_login_request(
        self,
        *,
        challenge_id: str,
        generation: int,
        channel: OtpChannel,
        purpose: OtpPurpose,
        identity_digest: str,
        encrypted_identity: str,
        request_id: str,
        ip_hash: str,
        expires_at: UTCDateTime,
    ) -> AuthOtpDeliveryDocument:
        now = utc_now()
        document = AuthOtpDeliveryDocument(
            challenge_id=challenge_id,
            generation=generation,
            channel=channel,
            purpose=purpose,
            identity_digest=identity_digest,
            encrypted_identity=encrypted_identity,
            request_id=request_id,
            ip_hash=ip_hash,
            stage=OtpDeliveryStage.RESOLUTION,
            status=OtpDeliveryStatus.PENDING_RESOLUTION,
            available_at=now,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        return await insert_document(
            self._collection,
            document,
            "Authentication OTP delivery",
        )

    async def create_registration_request(
        self,
        *,
        challenge_id: str,
        generation: int,
        identity_digest: str,
        encrypted_identity: str,
        encrypted_registration: str,
        request_id: str,
        ip_hash: str,
        expires_at: UTCDateTime,
    ) -> AuthOtpDeliveryDocument:
        now = utc_now()
        document = AuthOtpDeliveryDocument(
            challenge_id=challenge_id,
            generation=generation,
            channel=OtpChannel.EMAIL,
            purpose=OtpPurpose.REGISTRATION_EMAIL,
            identity_digest=identity_digest,
            encrypted_identity=encrypted_identity,
            encrypted_registration=encrypted_registration,
            request_id=request_id,
            ip_hash=ip_hash,
            stage=OtpDeliveryStage.RESOLUTION,
            status=OtpDeliveryStatus.PENDING_RESOLUTION,
            available_at=now,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        return await insert_document(
            self._collection,
            document,
            "Authentication OTP delivery",
        )

    async def create_delivery(
        self,
        *,
        challenge_id: str,
        generation: int,
        user_id: MongoObjectId,
        channel: OtpChannel,
        purpose: OtpPurpose,
        identity_digest: str,
        otp_digest: str,
        encrypted_code: str,
        request_id: str,
        ip_hash: str,
        expires_at: UTCDateTime,
        contact_change_id: str | None = None,
        contact_stage: str | None = None,
        encrypted_identity: str | None = None,
        session_id: MongoObjectId | None = None,
        session: AsyncClientSession | None = None,
    ) -> AuthOtpDeliveryDocument:
        now = utc_now()
        document = AuthOtpDeliveryDocument(
            challenge_id=challenge_id,
            generation=generation,
            user_id=user_id,
            channel=channel,
            purpose=purpose,
            identity_digest=identity_digest,
            otp_digest=otp_digest,
            encrypted_code=encrypted_code,
            request_id=request_id,
            ip_hash=ip_hash,
            stage=OtpDeliveryStage.DELIVERY,
            status=OtpDeliveryStatus.PENDING_DELIVERY,
            available_at=now,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
            contact_change_id=contact_change_id,
            contact_stage=contact_stage,
            encrypted_identity=encrypted_identity,
            session_id=session_id,
        )
        return await insert_document(
            self._collection,
            document,
            "Authentication OTP delivery",
            session=session,
        )

    async def cancel_pending(
        self,
        *,
        identity_digest: str,
        channel: OtpChannel,
        purpose: OtpPurpose,
        before_generation: int,
        session: AsyncClientSession | None = None,
    ) -> int:
        query = {
            "identity_digest": identity_digest,
            "channel": channel.value,
            "purpose": purpose.value,
            "$or": [
                {"generation": {"$lt": before_generation}},
                {"generation": {"$exists": False}},
            ],
            "status": {
                "$in": [
                    OtpDeliveryStatus.PENDING_RESOLUTION.value,
                    OtpDeliveryStatus.PENDING_DELIVERY.value,
                    OtpDeliveryStatus.PROCESSING.value,
                ]
            },
        }
        update = {
            "$set": {
                "status": OtpDeliveryStatus.SUPPRESSED.value,
                "user_id": None,
                "encrypted_identity": None,
                "encrypted_registration": None,
                "otp_digest": None,
                "encrypted_code": None,
                "lease_until": None,
                "lease_token": None,
                "updated_at": utc_now(),
            }
        }
        if session is None:
            result = await self._collection.update_many(query, update)
        else:
            result = await self._collection.update_many(query, update, session=session)
        return int(result.modified_count)

    async def suppress_challenge(
        self,
        challenge_id: str,
        *,
        generation: int,
    ) -> bool:
        result = await self._collection.update_one(
            {
                "challenge_id": challenge_id,
                "generation": generation,
                "status": {
                    "$in": [
                        OtpDeliveryStatus.PENDING_RESOLUTION.value,
                        OtpDeliveryStatus.PENDING_DELIVERY.value,
                        OtpDeliveryStatus.PROCESSING.value,
                    ]
                },
            },
            {
                "$set": {
                    "status": OtpDeliveryStatus.SUPPRESSED.value,
                    "user_id": None,
                    "encrypted_identity": None,
                    "encrypted_registration": None,
                    "otp_digest": None,
                    "encrypted_code": None,
                    "lease_until": None,
                    "lease_token": None,
                    "updated_at": utc_now(),
                }
            },
        )
        return result.modified_count == 1

    async def apply_provider_event(
        self,
        *,
        provider_reference: str,
        provider_status: str,
        event_id: str,
        event_at: datetime,
        event_rank: int,
        session: AsyncClientSession | None = None,
    ) -> ProviderEventOutcome:
        matches = await (
            self._collection.find(
                {
                    "provider_reference": provider_reference,
                    "channel": OtpChannel.EMAIL.value,
                },
                session=session,
            )
            .limit(2)
            .to_list(length=2)
        )
        if not matches:
            return ProviderEventOutcome.UNKNOWN_REFERENCE
        if len(matches) > 1:
            return ProviderEventOutcome.AMBIGUOUS_REFERENCE
        document = AuthOtpDeliveryDocument.model_validate(matches[0])
        if document.provider_event_id == event_id:
            return ProviderEventOutcome.ALREADY_PROCESSED
        if document.provider_event_rank > event_rank:
            return ProviderEventOutcome.STALE
        if document.provider_event_rank == event_rank:
            if document.provider_status == provider_status:
                return ProviderEventOutcome.ALREADY_PROCESSED
            return ProviderEventOutcome.STALE
        changes: dict[str, object] = {
            "provider_status": provider_status,
            "provider_event_id": event_id,
            "provider_event_at": event_at,
            "provider_event_rank": event_rank,
            "updated_at": utc_now(),
        }
        if provider_status == "delivered":
            changes["delivered_at"] = event_at
        result = await self._collection.update_one(
            {
                "_id": document.id,
                "provider_reference": provider_reference,
                "$or": [
                    {"provider_event_rank": {"$lt": event_rank}},
                    {"provider_event_rank": {"$exists": False}},
                ],
            },
            {"$set": changes},
            session=session,
        )
        if result.modified_count == 1:
            return ProviderEventOutcome.APPLIED
        return ProviderEventOutcome.STALE

    async def claim_next(
        self,
        *,
        lease_seconds: int = 60,
        email_target: tuple[str, tuple[str, ...]] | None = None,
        sms_target: tuple[str, tuple[str, ...]] | None = None,
        email_only: bool = False,
    ) -> AuthOtpDeliveryDocument | None:
        now = utc_now()
        target: dict[str, object] = {}
        target_count = int(email_target is not None) + int(sms_target is not None)
        target_count += int(email_only)
        if target_count > 1:
            raise ValueError("An outbox claim cannot combine delivery targets")
        if email_target is not None:
            challenge_id, digests = email_target
            target = {
                "channel": OtpChannel.EMAIL.value,
                "challenge_id": challenge_id,
                "identity_digest": {"$in": list(digests)},
            }
        elif sms_target is not None:
            challenge_id, digests = sms_target
            target = {
                "channel": OtpChannel.PHONE.value,
                "challenge_id": challenge_id,
                "identity_digest": {"$in": list(digests)},
            }
        elif email_only:
            target = {"channel": OtpChannel.EMAIL.value}
        raw = await self._collection.find_one_and_update(
            {
                **target,
                "expires_at": {"$gt": now},
                "$or": [
                    {
                        "status": {
                            "$in": [
                                OtpDeliveryStatus.PENDING_RESOLUTION.value,
                                OtpDeliveryStatus.PENDING_DELIVERY.value,
                            ]
                        },
                        "available_at": {"$lte": now},
                    },
                    {
                        "status": OtpDeliveryStatus.PROCESSING.value,
                        "lease_until": {"$lte": now},
                    },
                ],
            },
            {
                "$set": {
                    "status": OtpDeliveryStatus.PROCESSING.value,
                    "lease_until": now + timedelta(seconds=lease_seconds),
                    "lease_token": secrets.token_urlsafe(24),
                    "updated_at": now,
                }
            },
            sort=[("available_at", 1), ("created_at", 1)],
            return_document=ReturnDocument.AFTER,
        )
        return AuthOtpDeliveryDocument.model_validate(raw) if raw is not None else None

    async def promote_to_delivery(
        self,
        document: AuthOtpDeliveryDocument,
        *,
        user_id: MongoObjectId,
        otp_digest: str,
        encrypted_code: str,
    ) -> bool:
        now = utc_now()
        result = await self._collection.update_one(
            {
                "_id": document.id,
                "status": OtpDeliveryStatus.PROCESSING.value,
                "lease_token": document.lease_token,
                "lease_until": {"$gt": utc_now()},
                "stage": OtpDeliveryStage.RESOLUTION.value,
            },
            {
                "$set": {
                    "stage": OtpDeliveryStage.DELIVERY.value,
                    "status": OtpDeliveryStatus.PENDING_DELIVERY.value,
                    "user_id": user_id,
                    "otp_digest": otp_digest,
                    "encrypted_code": encrypted_code,
                    "encrypted_identity": None,
                    "encrypted_registration": None,
                    "available_at": now,
                    "lease_until": None,
                    "lease_token": None,
                    "updated_at": now,
                }
            },
        )
        return result.modified_count == 1

    async def begin_delivery_attempt(
        self,
        document: AuthOtpDeliveryDocument,
        *,
        maximum_attempts: int,
    ) -> AuthOtpDeliveryDocument | None:
        now = utc_now()
        raw = await self._collection.find_one_and_update(
            {
                "_id": document.id,
                "status": OtpDeliveryStatus.PROCESSING.value,
                "stage": OtpDeliveryStage.DELIVERY.value,
                "lease_token": document.lease_token,
                "lease_until": {"$gt": now + timedelta(seconds=30)},
                "delivery_attempts": {
                    "$eq": document.delivery_attempts,
                    "$lt": maximum_attempts,
                },
                "expires_at": {"$gt": now},
            },
            {
                "$inc": {"delivery_attempts": 1},
                "$set": {"updated_at": now},
            },
            return_document=ReturnDocument.AFTER,
        )
        return AuthOtpDeliveryDocument.model_validate(raw) if raw is not None else None

    async def authorize_send(
        self,
        document: AuthOtpDeliveryDocument,
        *,
        session: AsyncClientSession | None = None,
    ) -> bool:
        """Fence the final send after quota and generation checks.

        For SMS set the next possible send to expiry before network I/O.
        Only a confirmed safe retry can reopen it after a worker crash.
        """
        now = utc_now()
        changes: dict[str, object] = {"updated_at": now}
        if document.channel is OtpChannel.PHONE:
            changes["available_at"] = document.expires_at
        result = await self._collection.update_one(
            {
                "_id": document.id,
                "status": OtpDeliveryStatus.PROCESSING.value,
                "stage": OtpDeliveryStage.DELIVERY.value,
                "lease_token": document.lease_token,
                "generation": document.generation,
                "delivery_attempts": document.delivery_attempts,
                "available_at": {"$lte": now},
                "lease_until": {"$gt": now + timedelta(seconds=30)},
                "expires_at": {"$gt": now},
            },
            {"$set": changes},
            session=session,
        )
        return result.matched_count == 1

    async def retry(
        self,
        document: AuthOtpDeliveryDocument,
        *,
        available_at: UTCDateTime,
        error_code: OtpDeliveryErrorCode,
    ) -> bool:
        result = await self._collection.update_one(
            {
                "_id": document.id,
                "status": OtpDeliveryStatus.PROCESSING.value,
                "lease_token": document.lease_token,
                "lease_until": {"$gt": utc_now()},
            },
            {
                "$set": {
                    "status": OtpDeliveryStatus.PENDING_DELIVERY.value,
                    "available_at": available_at,
                    "last_error_code": error_code.value,
                    "lease_until": None,
                    "lease_token": None,
                    "updated_at": utc_now(),
                }
            },
        )
        return result.modified_count == 1

    async def finish(
        self,
        document: AuthOtpDeliveryDocument,
        *,
        status: OtpDeliveryStatus,
        error_code: OtpDeliveryErrorCode | None = None,
        accepted_only: bool = False,
        provider_reference: str | None = None,
    ) -> bool:
        if status not in {
            OtpDeliveryStatus.SENT,
            OtpDeliveryStatus.SUPPRESSED,
            OtpDeliveryStatus.FAILED,
        }:
            raise ValueError("Outbox completion status must be terminal")
        now = utc_now()
        changes: dict[str, object] = {
            "status": status.value,
            "user_id": None,
            "encrypted_identity": None,
            "encrypted_registration": None,
            "otp_digest": None,
            "encrypted_code": None,
            "lease_until": None,
            "lease_token": None,
            "delivered_at": now
            if status is OtpDeliveryStatus.SENT and not accepted_only
            else None,
            "last_error_code": error_code.value if error_code else None,
            "updated_at": now,
        }
        if provider_reference is not None:
            changes["provider_reference"] = provider_reference
            changes["provider_status"] = "accepted"
            changes["provider_event_rank"] = 10
        result = await self._collection.update_one(
            {
                "_id": document.id,
                "status": OtpDeliveryStatus.PROCESSING.value,
                "lease_token": document.lease_token,
                "lease_until": {"$gt": utc_now()},
            },
            {"$set": changes},
        )
        return result.modified_count == 1
