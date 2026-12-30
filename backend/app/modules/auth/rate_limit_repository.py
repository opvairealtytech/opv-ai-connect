from datetime import UTC, datetime, timedelta

from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.db.base import utc_now
from app.db.repository import Database
from app.modules.auth.rate_limit_models import AuthRateLimitDocument


class AuthRateLimitRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["auth_rate_limits"]

    async def increment(
        self,
        *,
        scope: str,
        identifier_hash: str,
        window_seconds: int,
        session: AsyncClientSession | None = None,
        at: datetime | None = None,
    ) -> tuple[AuthRateLimitDocument, bool]:
        now = at or utc_now()
        window_seconds = max(1, window_seconds)
        epoch_seconds = int(now.timestamp())
        window_start_seconds = epoch_seconds - (epoch_seconds % window_seconds)
        window_started_at = datetime.fromtimestamp(window_start_seconds, tz=UTC)
        expires_at = window_started_at + timedelta(seconds=window_seconds)
        query = {
            "scope": scope,
            "identifier_hash": identifier_hash,
            "window_started_at": window_started_at,
        }
        update = {
            "$inc": {"count": 1},
            "$set": {
                "expires_at": expires_at,
                "updated_at": now,
            },
            "$setOnInsert": {
                "created_at": now,
            },
        }
        try:
            raw = await self._collection.find_one_and_update(
                query,
                update,
                upsert=True,
                session=session,
                return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            if session is not None:
                raise  # Retry the entire transaction, never a single write.
            raw = await self._collection.find_one_and_update(
                query,
                update,
                return_document=ReturnDocument.AFTER,
            )
        if raw is None:
            raise RuntimeError("Failed to update authentication rate limit")
        document = AuthRateLimitDocument.model_validate(raw)
        return document, document.count == 1
