from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, UTCDateTime, utc_now
from app.db.repository import Database, insert_document
from app.modules.auth.audit_models import (
    AuthAuditEventDocument,
    AuthAuditEventType,
)


class AuthAuditRepository:
    def __init__(self, database: Database) -> None:
        self._collection = database["auth_audit_events"]

    async def append(
        self,
        *,
        event_type: AuthAuditEventType,
        outcome: str,
        request_id: str,
        normalized_email_hash: str | None = None,
        ip_hash: str | None = None,
        actor_user_id: MongoObjectId | None = None,
        reason_code: str | None = None,
        channel: str | None = None,
        device_type: str | None = None,
        browser_name: str | None = None,
        browser_version: str | None = None,
        os_name: str | None = None,
        os_version: str | None = None,
        session: AsyncClientSession | None = None,
    ) -> AuthAuditEventDocument:
        document = AuthAuditEventDocument(
            event_type=event_type,
            outcome=outcome,
            actor_user_id=actor_user_id,
            normalized_email_hash=normalized_email_hash,
            ip_hash=ip_hash,
            request_id=request_id,
            reason_code=reason_code,
            channel=channel,
            device_type=device_type,
            browser_name=browser_name,
            browser_version=browser_version,
            os_name=os_name,
            os_version=os_version,
            created_at=utc_now(),
        )
        return await insert_document(
            self._collection,
            document,
            "Authentication audit event",
            session=session,
        )

    async def has_event(
        self,
        *,
        event_type: AuthAuditEventType,
        request_id: str,
        actor_user_id: MongoObjectId | None = None,
        session: AsyncClientSession | None = None,
    ) -> bool:
        query: dict[str, object] = {
            "event_type": event_type.value,
            "request_id": request_id,
        }
        if actor_user_id is not None:
            query["actor_user_id"] = actor_user_id
        if session is None:
            raw = await self._collection.find_one(query, {"_id": 1})
        else:
            raw = await self._collection.find_one(query, {"_id": 1}, session=session)
        return raw is not None

    async def list_history(
        self,
        user_id: MongoObjectId,
        *,
        since: UTCDateTime,
        limit: int,
        offset: int,
    ) -> list[AuthAuditEventDocument]:
        cursor = self._collection.find(
            {
                "actor_user_id": user_id,
                "created_at": {"$gte": since},
                "event_type": {
                    "$in": [
                        "login_succeeded",
                        "verification_failed",
                        "session_revoked",
                        "refresh_reuse_detected",
                    ]
                },
            },
            sort=[("created_at", -1)],
            skip=offset,
            limit=limit,
        )
        return [
            AuthAuditEventDocument.model_validate(document) async for document in cursor
        ]
