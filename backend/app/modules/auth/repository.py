from pymongo import ReturnDocument

from app.db.base import MongoObjectId, UTCDateTime, utc_now
from app.db.repository import Database, insert_document
from app.modules.auth.models import (
    EmailVerificationTokenDocument,
    VerificationPurpose,
)


class EmailVerificationTokenRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["email_verification_tokens"]

    async def create(
        self,
        *,
        user_id: MongoObjectId,
        token_digest: str,
        expires_at: UTCDateTime,
        purpose: VerificationPurpose = VerificationPurpose.EMAIL_VERIFICATION,
    ) -> EmailVerificationTokenDocument:
        now = utc_now()
        document = EmailVerificationTokenDocument(
            user_id=user_id,
            token_digest=token_digest,
            purpose=purpose,
            created_at=now,
            expires_at=expires_at,
        )
        return await insert_document(
            self._collection,
            document,
            "Email verification token",
        )

    async def invalidate_for_user(
        self,
        user_id: MongoObjectId,
        purpose: VerificationPurpose = VerificationPurpose.EMAIL_VERIFICATION,
    ) -> int:
        now = utc_now()
        result = await self._collection.update_many(
            {
                "user_id": user_id,
                "purpose": purpose.value,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": now}},
        )
        return int(result.modified_count)

    async def consume(
        self,
        *,
        token_digest: str,
        purpose: VerificationPurpose = VerificationPurpose.EMAIL_VERIFICATION,
    ) -> EmailVerificationTokenDocument | None:
        now = utc_now()
        raw = await self._collection.find_one_and_update(
            {
                "token_digest": token_digest,
                "purpose": purpose.value,
                "expires_at": {"$gt": now},
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"consumed_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        if raw is None:
            return None
        return EmailVerificationTokenDocument.model_validate(raw)
