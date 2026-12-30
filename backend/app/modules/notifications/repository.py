import secrets
from datetime import datetime, timedelta

from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, UTCDateTime, utc_now
from app.db.exceptions import DuplicateRecordError
from app.db.repository import Database, insert_document
from app.integrations.resend_webhooks import ProviderEventOutcome
from app.modules.notifications.models import (
    NotificationChannel,
    NotificationDocument,
    NotificationStatus,
)

MAX_DELIVERY_ATTEMPTS = 5


class NotificationRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["notification_outbox"]

    async def enqueue(
        self,
        *,
        notification_id: str | None = None,
        contact_change_id: str,
        user_id: MongoObjectId,
        channel: NotificationChannel,
        encrypted_recipient: str,
        encrypted_message: str,
        expires_at: UTCDateTime,
        session: AsyncClientSession | None = None,
    ) -> NotificationDocument:
        now = utc_now()
        document = NotificationDocument(
            notification_id=notification_id or secrets.token_urlsafe(24),
            contact_change_id=contact_change_id,
            user_id=user_id,
            channel=channel,
            encrypted_recipient=encrypted_recipient,
            encrypted_message=encrypted_message,
            status=NotificationStatus.PENDING,
            attempts=0,
            available_at=now,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        return await insert_document(
            self._collection,
            document,
            "Security notification",
            session=session,
        )

    async def enqueue_if_absent(
        self,
        *,
        notification_id: str,
        contact_change_id: str,
        user_id: MongoObjectId,
        channel: NotificationChannel,
        encrypted_recipient: str,
        encrypted_message: str,
        expires_at: UTCDateTime,
        session: AsyncClientSession | None = None,
    ) -> bool:
        # A duplicate-key error aborts a MongoDB transaction even when caught.
        # Recognize already committed intents before replaying recovery inserts.
        if (
            session is not None
            and await self._collection.find_one(
                {
                    "notification_id": notification_id,
                    "user_id": user_id,
                    "contact_change_id": contact_change_id,
                    "channel": channel.value,
                },
                {"_id": 1},
                session=session,
            )
            is not None
        ):
            return False
        try:
            if session is None:
                await self.enqueue(
                    notification_id=notification_id,
                    contact_change_id=contact_change_id,
                    user_id=user_id,
                    channel=channel,
                    encrypted_recipient=encrypted_recipient,
                    encrypted_message=encrypted_message,
                    expires_at=expires_at,
                )
            else:
                await self.enqueue(
                    notification_id=notification_id,
                    contact_change_id=contact_change_id,
                    user_id=user_id,
                    channel=channel,
                    encrypted_recipient=encrypted_recipient,
                    encrypted_message=encrypted_message,
                    expires_at=expires_at,
                    session=session,
                )
        except DuplicateRecordError:
            if session is not None:
                raise
            return False
        return True

    async def claim_next(
        self,
        *,
        lease_seconds: int = 60,
        channel: NotificationChannel | None = None,
        notification_id: str | None = None,
    ) -> NotificationDocument | None:
        now = utc_now()
        query: dict[str, object] = {
            "expires_at": {"$gt": now},
            "$or": [
                {
                    "status": NotificationStatus.PENDING.value,
                    "available_at": {"$lte": now},
                },
                {
                    "status": NotificationStatus.PROCESSING.value,
                    "lease_until": {"$lte": now},
                },
            ],
        }
        if channel is not None:
            query["channel"] = channel.value
        if notification_id is not None:
            query["notification_id"] = notification_id
        raw = await self._collection.find_one_and_update(
            query,
            {
                "$set": {
                    "status": NotificationStatus.PROCESSING.value,
                    "lease_until": now + timedelta(seconds=lease_seconds),
                    "lease_token": secrets.token_urlsafe(24),
                    "updated_at": now,
                }
            },
            sort=[("available_at", 1), ("created_at", 1)],
            return_document=ReturnDocument.AFTER,
        )
        return NotificationDocument.model_validate(raw) if raw is not None else None

    async def finish(
        self,
        notification: NotificationDocument,
        *,
        status: NotificationStatus,
        provider_reference: str | None = None,
    ) -> bool:
        changes: dict[str, object] = {
            "status": status.value,
            "encrypted_recipient": "",
            "encrypted_message": "",
            "lease_until": None,
            "lease_token": None,
            "updated_at": utc_now(),
        }
        if provider_reference is not None:
            changes["provider_reference"] = provider_reference
            changes["provider_status"] = "accepted"
            changes["provider_event_rank"] = 10
        result = await self._collection.update_one(
            {
                "_id": notification.id,
                "status": NotificationStatus.PROCESSING.value,
                "lease_token": notification.lease_token,
                "lease_until": {"$gt": utc_now()},
            },
            {"$set": changes},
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
                {"provider_reference": provider_reference, "channel": "email"},
                session=session,
            )
            .limit(2)
            .to_list(length=2)
        )
        if not matches:
            return ProviderEventOutcome.UNKNOWN_REFERENCE
        if len(matches) > 1:
            return ProviderEventOutcome.AMBIGUOUS_REFERENCE
        document = NotificationDocument.model_validate(matches[0])
        if document.provider_event_id == event_id:
            return ProviderEventOutcome.ALREADY_PROCESSED
        if document.provider_event_rank > event_rank:
            return ProviderEventOutcome.STALE
        if document.provider_event_rank == event_rank:
            if document.provider_status == provider_status:
                return ProviderEventOutcome.ALREADY_PROCESSED
            return ProviderEventOutcome.STALE
        result = await self._collection.update_one(
            {
                "_id": document.id,
                "provider_reference": provider_reference,
                "$or": [
                    {"provider_event_rank": {"$lt": event_rank}},
                    {"provider_event_rank": {"$exists": False}},
                ],
            },
            {
                "$set": {
                    "provider_status": provider_status,
                    "provider_event_id": event_id,
                    "provider_event_at": event_at,
                    "provider_event_rank": event_rank,
                    "updated_at": utc_now(),
                }
            },
            session=session,
        )
        if result.modified_count == 1:
            return ProviderEventOutcome.APPLIED
        return ProviderEventOutcome.STALE

    async def reserve_attempt(
        self,
        notification: NotificationDocument,
        *,
        session: AsyncClientSession | None = None,
    ) -> bool:
        # Reserve before I/O so a crash cannot reset the provider budget.
        now = utc_now()
        changes: dict[str, object] = {"updated_at": now}
        if notification.channel is NotificationChannel.SMS:
            # A lost response or process crash must not reopen submission.
            changes["available_at"] = notification.expires_at
        result = await self._collection.update_one(
            {
                "_id": notification.id,
                "status": "processing",
                "lease_token": notification.lease_token,
                "lease_until": {"$gt": now + timedelta(seconds=30)},
                "expires_at": {"$gt": now},
                "available_at": {"$lte": now},
                "attempts": {
                    "$eq": notification.attempts,
                    "$lt": MAX_DELIVERY_ATTEMPTS,
                },
            },
            {"$inc": {"attempts": 1}, "$set": changes},
            session=session,
        )
        return result.modified_count == 1

    async def retry(
        self,
        notification: NotificationDocument,
        *,
        available_at: UTCDateTime,
    ) -> bool:
        if notification.attempts + 1 >= MAX_DELIVERY_ATTEMPTS:
            return await self.finish(notification, status=NotificationStatus.FAILED)
        result = await self._collection.update_one(
            {
                "_id": notification.id,
                "status": NotificationStatus.PROCESSING.value,
                "lease_token": notification.lease_token,
                "lease_until": {"$gt": utc_now()},
            },
            {
                "$set": {
                    "status": NotificationStatus.PENDING.value,
                    "available_at": available_at,
                    "lease_until": None,
                    "lease_token": None,
                    "updated_at": utc_now(),
                },
            },
        )
        return result.modified_count == 1

    async def defer(
        self,
        notification: NotificationDocument,
        *,
        available_at: UTCDateTime,
    ) -> bool:
        result = await self._collection.update_one(
            {
                "_id": notification.id,
                "status": NotificationStatus.PROCESSING.value,
                "lease_token": notification.lease_token,
                "lease_until": {"$gt": utc_now()},
            },
            {
                "$set": {
                    "status": NotificationStatus.PENDING.value,
                    "available_at": available_at,
                    "lease_until": None,
                    "lease_token": None,
                    "updated_at": utc_now(),
                }
            },
        )
        return result.modified_count == 1
