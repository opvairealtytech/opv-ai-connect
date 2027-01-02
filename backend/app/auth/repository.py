"""Async PyMongo repositories for authentication collections."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.database import ensure_utc, utc_now


class AuthRepository:
    """Data-access layer for auth collections."""

    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self.users = db["users"]
        self.pending_registrations = db["pending_registrations"]
        self.otp_challenges = db["otp_challenges"]
        self.sessions = db["sessions"]
        self.contact_changes = db["contact_change_requests"]
        self.audit_events = db["auth_audit_events"]
        self.rate_limits = db["rate_limits"]

    # ------------------------------------------------------------------
    # Rate limits
    # ------------------------------------------------------------------

    async def increment_rate_limit(
        self,
        *,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> bool:
        now = utc_now()
        expires_at = now + timedelta(seconds=window_seconds)
        for _ in range(2):
            await self.rate_limits.delete_one({"key": key, "expires_at": {"$lte": now}})
            try:
                doc = await self.rate_limits.find_one_and_update(
                    {"key": key},
                    {
                        "$inc": {"count": 1},
                        "$setOnInsert": {
                            "_id": str(uuid4()),
                            "key": key,
                            "expires_at": expires_at,
                        },
                    },
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
                assert doc is not None
                return int(doc["count"]) <= limit
            except DuplicateKeyError:
                continue
        return False

    # ------------------------------------------------------------------
    # Users
    # ------------------------------------------------------------------

    async def find_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        return await self.users.find_one({"_id": user_id})

    async def find_user_by_email_hash(self, email_hash: str) -> dict[str, Any] | None:
        return await self.users.find_one({"email_hash": email_hash})

    async def find_user_by_phone_hash(self, phone_hash: str) -> dict[str, Any] | None:
        return await self.users.find_one({"phone_hash": phone_hash})

    async def insert_user(
        self,
        doc: dict[str, Any],
        *,
        session: AsyncClientSession | None = None,
    ) -> None:
        await self.users.insert_one(doc, session=session)

    async def update_user_profile(
        self,
        user_id: str,
        *,
        first_name: str,
        last_name: str,
        country_code: str,
        company_website: str,
        marketing_consent: bool,
    ) -> dict[str, Any] | None:
        now = utc_now()
        full_name = f"{first_name} {last_name}".strip()
        return await self.users.find_one_and_update(
            {"_id": user_id},
            {
                "$set": {
                    "first_name": first_name,
                    "last_name": last_name,
                    "full_name": full_name,
                    "country_code": country_code,
                    "company_website": company_website,
                    "marketing_consent": marketing_consent,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    async def update_user_contact(
        self,
        user_id: str,
        *,
        channel: str,
        value: str,
        value_hash: str,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now()
        fields = (
            {"email": value, "email_hash": value_hash, "email_verified": True}
            if channel == "email"
            else {
                "phone_number": value,
                "phone_hash": value_hash,
                "phone_verified": True,
            }
        )
        fields["updated_at"] = now
        return await self.users.find_one_and_update(
            {"_id": user_id},
            {"$set": fields},
            session=session,
            return_document=ReturnDocument.AFTER,
        )

    # ------------------------------------------------------------------
    # Pending registrations
    # ------------------------------------------------------------------

    async def create_pending_registration(self, doc: dict[str, Any]) -> None:
        await self.pending_registrations.insert_one(doc)

    async def find_pending_registration_by_token_hash(
        self, token_hash: str
    ) -> dict[str, Any] | None:
        now = utc_now()
        return await self.pending_registrations.find_one(
            {"registration_token_hash": token_hash, "expires_at": {"$gt": now}}
        )

    async def update_pending_registration(
        self,
        reg_id: str,
        updates: dict[str, Any],
        *,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any] | None:
        updates["updated_at"] = utc_now()
        return await self.pending_registrations.find_one_and_update(
            {"_id": reg_id},
            {"$set": updates},
            session=session,
            return_document=ReturnDocument.AFTER,
        )

    async def delete_pending_registration(
        self,
        reg_id: str,
        *,
        session: AsyncClientSession | None = None,
    ) -> None:
        await self.pending_registrations.delete_one({"_id": reg_id}, session=session)

    # ------------------------------------------------------------------
    # OTP challenges
    # ------------------------------------------------------------------

    async def create_otp_challenge(self, doc: dict[str, Any]) -> None:
        await self.otp_challenges.insert_one(doc)

    async def find_otp_challenge(self, challenge_id: str) -> dict[str, Any] | None:
        return await self.otp_challenges.find_one({"_id": challenge_id})

    async def invalidate_challenges_for_registration(
        self,
        *,
        pending_registration_id: str,
        purpose: str,
    ) -> None:
        now = utc_now()
        await self.otp_challenges.update_many(
            {
                "pending_registration_id": pending_registration_id,
                "purpose": purpose,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": now}},
        )

    async def invalidate_challenges_for_contact_change(
        self, *, contact_change_id: str
    ) -> None:
        now = utc_now()
        await self.otp_challenges.update_many(
            {
                "contact_change_id": contact_change_id,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {"$set": {"invalidated_at": now}},
        )

    async def increment_otp_attempts(self, challenge_id: str) -> None:
        await self.otp_challenges.update_one(
            {"_id": challenge_id, "consumed_at": None},
            {"$inc": {"attempts": 1}},
        )

    async def consume_otp_challenge(
        self,
        *,
        challenge_id: str,
        purpose: str,
        max_attempts: int,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now()
        return await self.otp_challenges.find_one_and_update(
            {
                "_id": challenge_id,
                "purpose": purpose,
                "consumed_at": None,
                "invalidated_at": None,
                "expires_at": {"$gt": now},
                "attempts": {"$lt": max_attempts},
            },
            {"$set": {"consumed_at": now}},
            session=session,
            return_document=ReturnDocument.AFTER,
        )

    async def refresh_otp_challenge_for_resend(
        self,
        *,
        challenge_id: str,
        code_hmac: str,
        resend_available_at: datetime,
        expires_at: datetime,
    ) -> dict[str, Any] | None:
        return await self.otp_challenges.find_one_and_update(
            {
                "_id": challenge_id,
                "consumed_at": None,
                "invalidated_at": None,
            },
            {
                "$set": {
                    "code_hmac": code_hmac,
                    "attempts": 0,
                    "resend_available_at": resend_available_at,
                    "expires_at": expires_at,
                },
                "$inc": {"resend_count": 1},
            },
            return_document=ReturnDocument.AFTER,
        )

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------

    async def create_session(
        self,
        doc: dict[str, Any],
        *,
        session: AsyncClientSession | None = None,
    ) -> None:
        await self.sessions.insert_one(doc, session=session)

    async def find_session_by_id(self, session_id: str) -> dict[str, Any] | None:
        return await self.sessions.find_one({"_id": session_id})

    async def rotate_session_refresh(
        self,
        *,
        old_refresh_hash: str,
        new_refresh_hash: str,
        new_expires_at: datetime,
    ) -> dict[str, Any] | None:
        now = utc_now()
        return await self.sessions.find_one_and_update(
            {
                "refresh_token_hash": old_refresh_hash,
                "revoked_at": None,
                "expires_at": {"$gt": now},
            },
            {
                "$set": {
                    "refresh_token_hash": new_refresh_hash,
                    "last_seen_at": now,
                    "expires_at": new_expires_at,
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    async def update_session_reauth(self, session_id: str) -> None:
        now = utc_now()
        await self.sessions.update_one(
            {"_id": session_id, "revoked_at": None},
            {"$set": {"last_reauth_at": now, "last_seen_at": now}},
        )

    async def list_active_sessions(self, user_id: str) -> list[dict[str, Any]]:
        now = utc_now()
        cursor = self.sessions.find(
            {
                "user_id": user_id,
                "revoked_at": None,
                "expires_at": {"$gt": now},
            }
        ).sort("last_seen_at", DESCENDING)
        return await cursor.to_list(length=50)

    async def revoke_session(
        self,
        *,
        session_id: str,
        user_id: str,
        reason: str,
    ) -> bool:
        now = utc_now()
        result = await self.sessions.update_one(
            {"_id": session_id, "user_id": user_id, "revoked_at": None},
            {"$set": {"revoked_at": now, "revoke_reason": reason}},
        )
        return result.modified_count > 0

    async def revoke_all_sessions(
        self,
        *,
        user_id: str,
        reason: str,
        exclude_session_id: str | None = None,
        session: AsyncClientSession | None = None,
    ) -> int:
        now = utc_now()
        query: dict[str, Any] = {"user_id": user_id, "revoked_at": None}
        if exclude_session_id is not None:
            query["_id"] = {"$ne": exclude_session_id}
        result = await self.sessions.update_many(
            query,
            {"$set": {"revoked_at": now, "revoke_reason": reason}},
            session=session,
        )
        return int(result.modified_count)

    # ------------------------------------------------------------------
    # Contact changes
    # ------------------------------------------------------------------

    async def create_contact_change(self, doc: dict[str, Any]) -> None:
        await self.contact_changes.insert_one(doc)

    async def find_contact_change(
        self, request_id: str, user_id: str
    ) -> dict[str, Any] | None:
        return await self.contact_changes.find_one(
            {"_id": request_id, "user_id": user_id}
        )

    async def complete_contact_change(
        self,
        *,
        request_id: str,
        user_id: str,
        session: AsyncClientSession | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now()
        return await self.contact_changes.find_one_and_update(
            {
                "_id": request_id,
                "user_id": user_id,
                "completed_at": None,
                "cancelled_at": None,
                "expires_at": {"$gt": now},
            },
            {"$set": {"completed_at": now}},
            session=session,
            return_document=ReturnDocument.AFTER,
        )

    async def cancel_contact_change(self, *, request_id: str, user_id: str) -> bool:
        now = utc_now()
        result = await self.contact_changes.update_one(
            {
                "_id": request_id,
                "user_id": user_id,
                "completed_at": None,
                "cancelled_at": None,
            },
            {"$set": {"cancelled_at": now}},
        )
        return result.modified_count > 0

    # ------------------------------------------------------------------
    # Audit events
    # ------------------------------------------------------------------

    async def record_audit(
        self,
        *,
        event_type: str,
        outcome: str,
        user_id: str | None = None,
        session_id: str | None = None,
        channel: str | None = None,
        device_label: str | None = None,
        ip_hash: str | None = None,
        detail: str | None = None,
        session: AsyncClientSession | None = None,
    ) -> None:
        await self.audit_events.insert_one(
            {
                "_id": str(uuid4()),
                "user_id": user_id,
                "session_id": session_id,
                "event_type": event_type,
                "outcome": outcome,
                "channel": channel,
                "device_label": device_label,
                "ip_hash": ip_hash,
                "detail": detail,
                "created_at": utc_now(),
            },
            session=session,
        )

    async def list_login_history(
        self, user_id: str, *, limit: int = 30
    ) -> list[dict[str, Any]]:
        cursor = self.audit_events.find({"user_id": user_id}).sort(
            "created_at", DESCENDING
        )
        return await cursor.to_list(length=limit)

    @staticmethod
    def is_expired(expires_at: datetime) -> bool:
        return ensure_utc(expires_at) <= utc_now()
