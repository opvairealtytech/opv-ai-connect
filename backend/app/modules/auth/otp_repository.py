from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.db.base import MongoObjectId, UTCDateTime, utc_now
from app.db.repository import Database, insert_document
from app.modules.auth.models import (
    ActiveOtpChallengeDocument,
    AuthSessionDocument,
    OtpChallengeDocument,
    OtpChannel,
    OtpPurpose,
)


class ActiveOtpChallengeRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["auth_otp_active_challenges"]

    async def supersede(
        self,
        *,
        identity_digest: str,
        channel: OtpChannel,
        purpose: OtpPurpose,
        challenge_id: str,
        user_id: MongoObjectId | None,
        otp_digest: str | None,
        expires_at: UTCDateTime,
        contact_change_id: str | None = None,
        contact_stage: str | None = None,
        session_id: MongoObjectId | None = None,
        session: AsyncClientSession | None = None,
    ) -> ActiveOtpChallengeDocument:
        now = utc_now()
        query = {
            "identity_digest": identity_digest,
            "channel": channel.value,
            "purpose": purpose.value,
        }
        update = {
            "$inc": {"generation": 1},
            "$set": {
                "challenge_id": challenge_id,
                "user_id": user_id,
                "otp_digest": otp_digest,
                "attempt_count": 0,
                "created_at": now,
                "updated_at": now,
                "expires_at": expires_at,
                "consumed_at": None,
                "invalidated_at": None,
                "contact_change_id": contact_change_id,
                "contact_stage": contact_stage,
                "session_id": session_id,
            },
        }
        try:
            if session is None:
                raw = await self._collection.find_one_and_update(
                    query,
                    update,
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
            else:
                raw = await self._collection.find_one_and_update(
                    query,
                    update,
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                    session=session,
                )
        except DuplicateKeyError:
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
        if raw is None:
            raise RuntimeError("Failed to supersede the active OTP challenge")
        return ActiveOtpChallengeDocument.model_validate(raw)

    async def get_by_challenge_id(
        self, challenge_id: str
    ) -> ActiveOtpChallengeDocument | None:
        raw = await self._collection.find_one({"challenge_id": challenge_id})
        return (
            ActiveOtpChallengeDocument.model_validate(raw) if raw is not None else None
        )

    async def get_by_user_and_purpose(
        self,
        *,
        user_id: MongoObjectId,
        purpose: OtpPurpose,
    ) -> ActiveOtpChallengeDocument | None:
        raw = await self._collection.find_one(
            {
                "user_id": user_id,
                "purpose": purpose.value,
                "consumed_at": None,
                "invalidated_at": None,
                "expires_at": {"$gt": utc_now()},
            },
            sort=[("created_at", -1)],
        )
        return (
            ActiveOtpChallengeDocument.model_validate(raw) if raw is not None else None
        )

    async def activate(
        self,
        *,
        challenge_id: str,
        generation: int,
        user_id: MongoObjectId,
        otp_digest: str,
    ) -> bool:
        now = utc_now()
        result = await self._collection.update_one(
            {
                "challenge_id": challenge_id,
                "generation": generation,
                "otp_digest": None,
                "consumed_at": None,
                "invalidated_at": None,
                "expires_at": {"$gt": now},
            },
            {
                "$set": {
                    "user_id": user_id,
                    "otp_digest": otp_digest,
                    "updated_at": now,
                }
            },
        )
        return result.modified_count == 1

    async def increment_attempt(
        self,
        challenge_id: str,
        *,
        generation: int,
        maximum_attempts: int,
    ) -> bool:
        now = utc_now()
        result = await self._collection.update_one(
            {
                "challenge_id": challenge_id,
                "generation": generation,
                "expires_at": {"$gt": now},
                "attempt_count": {"$lt": maximum_attempts},
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$inc": {"attempt_count": 1}, "$set": {"updated_at": now}},
        )
        return result.modified_count == 1

    async def consume(
        self,
        challenge_id: str,
        *,
        generation: int,
        otp_digest: str,
        maximum_attempts: int,
        session: AsyncClientSession | None = None,
    ) -> ActiveOtpChallengeDocument | None:
        now = utc_now()
        query = {
            "challenge_id": challenge_id,
            "generation": generation,
            "otp_digest": otp_digest,
            "expires_at": {"$gt": now},
            "attempt_count": {"$lt": maximum_attempts},
            "consumed_at": None,
            "invalidated_at": None,
        }
        update = {"$set": {"consumed_at": now, "updated_at": now}}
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
        return (
            ActiveOtpChallengeDocument.model_validate(raw) if raw is not None else None
        )

    async def invalidate(
        self,
        challenge_id: str,
        *,
        generation: int,
    ) -> bool:
        result = await self._collection.update_one(
            {
                "challenge_id": challenge_id,
                "generation": generation,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": utc_now(), "updated_at": utc_now()}},
        )
        return result.modified_count == 1

    async def invalidate_for_user(self, user_id: MongoObjectId) -> int:
        result = await self._collection.update_many(
            {
                "user_id": user_id,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": utc_now(), "updated_at": utc_now()}},
        )
        return int(result.modified_count)

    async def invalidate_contact_change(
        self,
        user_id: MongoObjectId,
        *,
        operation_id: str,
    ) -> int:
        result = await self._collection.update_many(
            {
                "user_id": user_id,
                "contact_change_id": operation_id,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": utc_now(), "updated_at": utc_now()}},
        )
        return int(result.modified_count)


class OtpChallengeRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["auth_otp_challenges"]

    async def create(
        self,
        *,
        challenge_id: str,
        user_id: MongoObjectId,
        channel: OtpChannel,
        purpose: OtpPurpose,
        identifier_digest: str,
        otp_digest: str,
        expires_at: UTCDateTime,
    ) -> OtpChallengeDocument:
        document = OtpChallengeDocument(
            challenge_id=challenge_id,
            user_id=user_id,
            channel=channel,
            purpose=purpose,
            identifier_digest=identifier_digest,
            otp_digest=otp_digest,
            expires_at=expires_at,
        )
        return await insert_document(
            self._collection,
            document,
            "Authentication OTP challenge",
        )

    async def get(self, challenge_id: str) -> OtpChallengeDocument | None:
        raw = await self._collection.find_one({"challenge_id": challenge_id})
        return OtpChallengeDocument.model_validate(raw) if raw is not None else None

    async def invalidate_previous(
        self,
        user_id: MongoObjectId,
        *,
        channel: OtpChannel,
        purpose: OtpPurpose,
    ) -> int:
        result = await self._collection.update_many(
            {
                "user_id": user_id,
                "channel": channel.value,
                "purpose": purpose.value,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": utc_now()}},
        )
        return int(result.modified_count)

    async def invalidate_by_identity(
        self,
        identity_digest: str,
        *,
        channel: OtpChannel,
        purpose: OtpPurpose,
    ) -> int:
        result = await self._collection.update_many(
            {
                "identifier_digest": identity_digest,
                "channel": channel.value,
                "purpose": purpose.value,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": utc_now()}},
        )
        return int(result.modified_count)

    async def invalidate(self, challenge_id: str) -> bool:
        result = await self._collection.update_one(
            {
                "challenge_id": challenge_id,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": utc_now()}},
        )
        return result.modified_count == 1

    async def increment_attempt(
        self,
        challenge_id: str,
        *,
        maximum_attempts: int,
    ) -> bool:
        now = utc_now()
        result = await self._collection.update_one(
            {
                "challenge_id": challenge_id,
                "expires_at": {"$gt": now},
                "attempt_count": {"$lt": maximum_attempts},
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$inc": {"attempt_count": 1}},
        )
        return result.modified_count == 1

    async def consume(
        self,
        challenge_id: str,
        *,
        otp_digest: str,
        maximum_attempts: int,
    ) -> OtpChallengeDocument | None:
        now = utc_now()
        raw = await self._collection.find_one_and_update(
            {
                "challenge_id": challenge_id,
                "otp_digest": otp_digest,
                "expires_at": {"$gt": now},
                "attempt_count": {"$lt": maximum_attempts},
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"consumed_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return OtpChallengeDocument.model_validate(raw) if raw is not None else None


class AuthSessionRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["auth_sessions"]

    async def create(
        self,
        *,
        session_id: MongoObjectId,
        user_id: MongoObjectId,
        refresh_generation: int,
        refresh_token_digest: str,
        identity_digest: str,
        expires_at: UTCDateTime,
        device_type: str = "unknown",
        browser_name: str | None = None,
        browser_version: str | None = None,
        os_name: str | None = None,
        os_version: str | None = None,
    ) -> AuthSessionDocument:
        now = utc_now()
        document = AuthSessionDocument(
            id=session_id,
            user_id=user_id,
            refresh_generation=refresh_generation,
            refresh_token_digest=refresh_token_digest,
            identity_digest=identity_digest,
            created_at=now,
            last_used_at=now,
            expires_at=expires_at,
            device_type=device_type,
            browser_name=browser_name,
            browser_version=browser_version,
            os_name=os_name,
            os_version=os_version,
        )
        return await insert_document(
            self._collection,
            document,
            "Authentication session",
        )

    async def get(self, session_id: MongoObjectId) -> AuthSessionDocument | None:
        raw = await self._collection.find_one({"_id": session_id})
        return AuthSessionDocument.model_validate(raw) if raw is not None else None

    async def rotate(
        self,
        session_id: MongoObjectId,
        *,
        generation: int,
        presented_digest: str,
        next_digest: str,
        expires_at: UTCDateTime,
    ) -> AuthSessionDocument | None:
        now = utc_now()
        raw = await self._collection.find_one_and_update(
            {
                "_id": session_id,
                "refresh_generation": generation,
                "refresh_token_digest": presented_digest,
                "expires_at": {"$gt": now},
                "revoked_at": None,
            },
            {
                "$set": {
                    "refresh_generation": generation + 1,
                    "refresh_token_digest": next_digest,
                    "last_used_at": now,
                    "expires_at": expires_at,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return AuthSessionDocument.model_validate(raw) if raw is not None else None

    async def revoke(
        self,
        session_id: MongoObjectId,
        *,
        reason: str,
        user_id: MongoObjectId | None = None,
        session: AsyncClientSession | None = None,
    ) -> bool:
        query: dict[str, object] = {"_id": session_id, "revoked_at": None}
        if user_id is not None:
            query.update(user_id=user_id, expires_at={"$gt": utc_now()})
        result = await self._collection.update_one(
            query,
            {
                "$set": {
                    "revoked_at": utc_now(),
                    "revoked_reason": reason,
                }
            },
            session=session,
        )
        return result.modified_count == 1

    async def list_active_by_user(
        self,
        user_id: MongoObjectId,
    ) -> list[AuthSessionDocument]:
        now = utc_now()
        cursor = self._collection.find(
            {
                "user_id": user_id,
                "revoked_at": None,
                "expires_at": {"$gt": now},
            },
        )
        return [
            AuthSessionDocument.model_validate(document) async for document in cursor
        ]

    async def revoke_for_user(
        self,
        user_id: MongoObjectId,
        *,
        reason: str,
        except_session_id: MongoObjectId | None = None,
        session: AsyncClientSession | None = None,
    ) -> int:
        query: dict[str, object] = {
            "user_id": user_id,
            "revoked_at": None,
        }
        if reason == "logout_all":
            query["expires_at"] = {"$gt": utc_now()}
        if except_session_id is not None:
            query["_id"] = {"$ne": except_session_id}
        update = {
            "$set": {
                "revoked_at": utc_now(),
                "revoked_reason": reason,
            }
        }
        if session is None:
            result = await self._collection.update_many(query, update)
        else:
            result = await self._collection.update_many(query, update, session=session)
        return int(result.modified_count)

    async def touch(self, session_id: MongoObjectId) -> bool:
        result = await self._collection.update_one(
            {"_id": session_id, "revoked_at": None},
            {"$set": {"last_used_at": utc_now()}},
        )
        return result.modified_count == 1

    async def record_reauthentication(
        self,
        session_id: MongoObjectId,
        *,
        user_id: MongoObjectId,
    ) -> AuthSessionDocument | None:
        now = utc_now()
        raw = await self._collection.find_one_and_update(
            {
                "_id": session_id,
                "user_id": user_id,
                "revoked_at": None,
                "expires_at": {"$gt": now},
            },
            {
                "$set": {
                    "last_reauthenticated_at": now,
                    "last_used_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return AuthSessionDocument.model_validate(raw) if raw is not None else None
