from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, UTCDateTime, utc_now
from app.db.repository import Database, insert_document
from app.modules.auth.models import (
    ContactChangeDocument,
    ContactChangePurpose,
    ContactChangeStage,
)


class ContactChangeRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["auth_contact_change_challenges"]

    async def create(
        self,
        *,
        challenge_id: str,
        user_id: MongoObjectId,
        purpose: ContactChangePurpose,
        operation_id: str,
        stage: ContactChangeStage,
        current_identity_hash: str,
        target_identity_hash: str,
        target_identity_encrypted: str | None,
        otp_digest: str,
        expires_at: UTCDateTime,
        session: AsyncClientSession | None = None,
    ) -> ContactChangeDocument:
        now = utc_now()
        document = ContactChangeDocument(
            challenge_id=challenge_id,
            user_id=user_id,
            purpose=purpose,
            operation_id=operation_id,
            stage=stage,
            current_identity_hash=current_identity_hash,
            target_identity_hash=target_identity_hash,
            target_identity_encrypted=target_identity_encrypted,
            otp_digest=otp_digest,
            attempt_count=0,
            created_at=now,
            expires_at=expires_at,
        )
        return await insert_document(
            self._collection,
            document,
            "Authentication contact-change challenge",
            session=session,
        )

    async def increment_attempt(
        self,
        *,
        challenge_id: str,
        user_id: MongoObjectId,
        purpose: ContactChangePurpose,
        operation_id: str,
        stage: ContactChangeStage,
        maximum_attempts: int,
        session: AsyncClientSession | None = None,
    ) -> bool:
        query = {
            "challenge_id": challenge_id,
            "user_id": user_id,
            "purpose": purpose.value,
            "operation_id": operation_id,
            "stage": stage.value,
            "expires_at": {"$gt": utc_now()},
            "attempt_count": {"$lt": maximum_attempts},
            "consumed_at": None,
            "invalidated_at": None,
        }
        update = {"$inc": {"attempt_count": 1}}
        if session is None:
            result = await self._collection.update_one(query, update)
        else:
            result = await self._collection.update_one(query, update, session=session)
        return result.modified_count == 1

    async def consume(
        self,
        *,
        challenge_id: str,
        user_id: MongoObjectId,
        purpose: ContactChangePurpose,
        operation_id: str,
        stage: ContactChangeStage,
        otp_digest: str,
        maximum_attempts: int,
        session: AsyncClientSession | None = None,
    ) -> ContactChangeDocument | None:
        now = utc_now()
        query = {
            "challenge_id": challenge_id,
            "user_id": user_id,
            "purpose": purpose.value,
            "operation_id": operation_id,
            "stage": stage.value,
            "otp_digest": otp_digest,
            "expires_at": {"$gt": now},
            "attempt_count": {"$lt": maximum_attempts},
            "consumed_at": None,
            "invalidated_at": None,
        }
        update = {"$set": {"consumed_at": now}}
        if session is None:
            raw = await self._collection.find_one_and_update(
                query,
                update,
                return_document=ReturnDocument.AFTER,
            )
        else:
            raw = await self._collection.find_one_and_update(
                query,
                update,
                return_document=ReturnDocument.AFTER,
                session=session,
            )
        return ContactChangeDocument.model_validate(raw) if raw is not None else None

    async def invalidate_for_user(
        self,
        user_id: MongoObjectId,
        *,
        purpose: ContactChangePurpose,
        operation_id: str | None = None,
        stage: ContactChangeStage | None = None,
    ) -> int:
        query: dict[str, object] = {
            "user_id": user_id,
            "purpose": purpose.value,
            "consumed_at": None,
            "invalidated_at": None,
        }
        if operation_id is not None:
            query["operation_id"] = operation_id
        if stage is not None:
            query["stage"] = stage.value
        result = await self._collection.update_many(
            query,
            {"$set": {"invalidated_at": utc_now()}},
        )
        return int(result.modified_count)

    async def get(
        self,
        *,
        operation_id: str,
        user_id: MongoObjectId,
        purpose: ContactChangePurpose,
        stage: ContactChangeStage,
    ) -> ContactChangeDocument | None:
        raw = await self._collection.find_one(
            {
                "operation_id": operation_id,
                "user_id": user_id,
                "purpose": purpose.value,
                "stage": stage.value,
                "consumed_at": None,
                "invalidated_at": None,
            }
        )
        return ContactChangeDocument.model_validate(raw) if raw is not None else None

    async def get_operation_stage(
        self,
        *,
        operation_id: str,
        user_id: MongoObjectId,
        purpose: ContactChangePurpose,
        stage: ContactChangeStage,
        session: AsyncClientSession | None = None,
    ) -> ContactChangeDocument | None:
        query = {
            "operation_id": operation_id,
            "user_id": user_id,
            "purpose": purpose.value,
            "stage": stage.value,
        }
        if session is None:
            raw = await self._collection.find_one(query)
        else:
            raw = await self._collection.find_one(query, session=session)
        return ContactChangeDocument.model_validate(raw) if raw is not None else None

    async def existing_verified(
        self,
        *,
        operation_id: str,
        user_id: MongoObjectId,
        purpose: ContactChangePurpose,
    ) -> bool:
        raw = await self._collection.find_one(
            {
                "operation_id": operation_id,
                "user_id": user_id,
                "purpose": purpose.value,
                "stage": ContactChangeStage.EXISTING.value,
                "consumed_at": {"$ne": None},
                "invalidated_at": None,
                "expires_at": {"$gt": utc_now()},
            }
        )
        return raw is not None

    async def mark_completed(
        self,
        *,
        operation_id: str,
        user_id: MongoObjectId,
        session: AsyncClientSession | None = None,
    ) -> bool:
        query = {
            "operation_id": operation_id,
            "user_id": user_id,
            "invalidated_at": None,
        }
        update = {"$set": {"completed_at": utc_now()}}
        if session is None:
            result = await self._collection.update_many(query, update)
        else:
            result = await self._collection.update_many(query, update, session=session)
        return result.modified_count >= 1

    async def is_completed(
        self,
        *,
        operation_id: str,
        user_id: MongoObjectId,
    ) -> bool:
        raw = await self._collection.find_one(
            {
                "operation_id": operation_id,
                "user_id": user_id,
                "completed_at": {"$ne": None},
            }
        )
        return raw is not None
