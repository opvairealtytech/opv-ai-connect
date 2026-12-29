import secrets
from datetime import timedelta

from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, UTCDateTime, utc_now
from app.db.exceptions import DuplicateRecordError
from app.db.repository import Database, insert_document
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
            return False
        return True

    async def claim_next(
        self, *, lease_seconds: int = 60
    ) -> NotificationDocument | None:
        now = utc_now()
        raw = await self._collection.find_one_and_update(
            {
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
            },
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
    ) -> bool:
        result = await self._collection.update_one(
            {
                "_id": notification.id,
                "status": NotificationStatus.PROCESSING.value,
                "lease_token": notification.lease_token,
            },
            {
                "$set": {
                    "status": status.value,
                    "encrypted_recipient": "",
                    "encrypted_message": "",
                    "lease_until": None,
                    "lease_token": None,
                    "updated_at": utc_now(),
                }
            },
        )
        return result.modified_count == 1

    async def reserve_attempt(self, notification: NotificationDocument) -> bool:
        # Reserve before I/O so a crash cannot reset the provider budget.
        now = utc_now()
        result = await self._collection.update_one(
            {
                "_id": notification.id,
                "status": "processing",
                "lease_token": notification.lease_token,
                "lease_until": {"$gt": now + timedelta(seconds=30)},
                "expires_at": {"$gt": now},
                "attempts": {
                    "$eq": notification.attempts,
                    "$lt": MAX_DELIVERY_ATTEMPTS,
                },
            },
            {"$inc": {"attempts": 1}, "$set": {"updated_at": now}},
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
