"""Read-only Atlas probe for manual RQ4A step-by-step verification.

Connects ONLY as opv_backup_dev to opv-connect-dev.50wow18.mongodb.net /
opv_ai_connect_dev with verified TLS. Prints sanitized state for the
selected test user/organization/agent without exposing secrets or OTPs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from bson import ObjectId
from pymongo import AsyncMongoClient

from app.core.v8_target import LOCAL_URI
from app.modules.auth.privacy import hmac_sha256

APPROVED_HOST = "opv-connect-dev.50wow18.mongodb.net"
APPROVED_DB = "opv_ai_connect_dev"
APPROVED_USER = "opv_backup_dev"
_FORBIDDEN_QUERY = {
    ("tls", "false"),
    ("ssl", "false"),
    ("tlsinsecure", "true"),
    ("tlsallowinvalidcertificates", "true"),
    ("tlsallowinvalidhostnames", "true"),
}


def _validate_uri(uri: str) -> None:
    parsed = urlsplit(uri)
    if parsed.scheme != "mongodb+srv":
        raise SystemExit("Rejected URI: scheme must be mongodb+srv.")
    if parsed.hostname != APPROVED_HOST:
        raise SystemExit(f"Rejected URI: host must be {APPROVED_HOST}.")
    if unquote(parsed.username or "") != APPROVED_USER:
        raise SystemExit(f"Rejected URI: username must be {APPROVED_USER}.")
    if parsed.path.lstrip("/") not in ("", APPROVED_DB):
        raise SystemExit(f"Rejected URI: database path must be {APPROVED_DB}.")
    for k, v in parse_qsl(parsed.query, keep_blank_values=True):
        if (k.lower(), v.lower()) in _FORBIDDEN_QUERY:
            raise SystemExit(f"Rejected URI: insecure TLS option {k}={v}.")


def _mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    return f"{local[:2]}***@{domain}"


def _mask_phone(phone: str | None) -> str | None:
    if not phone or len(phone) < 6:
        return phone
    return f"{phone[:3]}******{phone[-4:]}"


async def _probe(
    email: str | None,
    org_id: str | None,
    agent_id: str | None,
    challenge_id: str | None,
    *,
    local_db: str | None = None,
) -> dict[str, Any]:
    if local_db:
        client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
            LOCAL_URI, tz_aware=True, serverSelectionTimeoutMS=5000
        )
        db_name = local_db
    else:
        uri = os.environ.get("ATLAS_READONLY_URI", "")
        if not uri:
            raise SystemExit("ATLAS_READONLY_URI is not set.")
        _validate_uri(uri)
        client = AsyncMongoClient(
            uri, tls=True, tz_aware=True, serverSelectionTimeoutMS=5000
        )
        db_name = APPROVED_DB
    try:
        db = client.get_database(db_name)
        out: dict[str, Any] = {}
        if email:
            normalized = email.strip().lower()
            user = await db["users"].find_one({"normalized_email": normalized})
            if user is None:
                out["user"] = None
                out["sessions"] = []
            else:
                uid = user["_id"]
                sessions = [
                    {
                        "id": str(s["_id"]),
                        "refresh_generation": s.get("refresh_generation"),
                        "revoked_at": s.get("revoked_at"),
                        "expires_at": s.get("expires_at"),
                    }
                    async for s in db["auth_sessions"].find({"user_id": uid})
                ]
                out["user"] = {
                    "id": str(uid),
                    "email_masked": _mask_email(str(user.get("email", ""))),
                    "phone_masked": _mask_phone(
                        str(user["phone_number"]) if user.get("phone_number") else None
                    ),
                    "status": user.get("status"),
                    "onboarding_status": user.get("onboarding_status"),
                    "email_verified": user.get("email_verified_at") is not None,
                    "phone_verified": user.get("phone_verified_at") is not None,
                    "updated_at": user.get("updated_at"),
                }
                out["sessions"] = sessions
            now = datetime.now(tz=UTC)
            otp_secret = os.environ.get("AUTH_OTP_SECRET", "")
            if otp_secret:
                auth_digest = hmac_sha256(otp_secret, "auth_identity", normalized)
                pending_outbox = await db["auth_otp_delivery_outbox"].count_documents(
                    {
                        "identity_digest": auth_digest,
                        "expires_at": {"$gt": now},
                        "status": {
                            "$in": [
                                "pending_resolution",
                                "pending_delivery",
                                "processing",
                            ]
                        },
                    }
                )
                out["unexpired_pending_outbox_for_email"] = pending_outbox
            else:
                out["unexpired_pending_outbox_for_email"] = 0
        if org_id and ObjectId.is_valid(org_id):
            org = await db["organizations"].find_one({"_id": ObjectId(org_id)})
            out["organization"] = (
                {
                    "id": str(org["_id"]),
                    "name": org.get("name"),
                    "slug": org.get("slug"),
                    "status": org.get("status"),
                }
                if org
                else None
            )
        if agent_id and ObjectId.is_valid(agent_id):
            ag = await db["agent_definitions"].find_one({"_id": ObjectId(agent_id)})
            vers = await db["agent_versions"].count_documents(
                {"agent_id": ObjectId(agent_id)}
            )
            out["agent"] = (
                {
                    "id": str(ag["_id"]),
                    "name": ag.get("name"),
                    "revision": ag.get("revision"),
                    "status": ag.get("status"),
                    "current_version_id": str(ag["current_version_id"])
                    if ag.get("current_version_id")
                    else None,
                    "published_versions_count": vers,
                }
                if ag
                else None
            )
        if challenge_id:
            now = datetime.now(tz=UTC)
            outbox = await db["auth_otp_delivery_outbox"].find_one(
                {"challenge_id": challenge_id},
                {
                    "_id": 0,
                    "stage": 1,
                    "status": 1,
                    "delivery_attempts": 1,
                    "expires_at": 1,
                    "created_at": 1,
                },
            )
            active = await db["auth_otp_active_challenges"].find_one(
                {"challenge_id": challenge_id},
                {
                    "_id": 0,
                    "attempt_count": 1,
                    "expires_at": 1,
                    "consumed_at": 1,
                    "invalidated_at": 1,
                },
            )
            exp_at = outbox.get("expires_at") if outbox else None
            out["queued_challenge"] = {
                "outbox": outbox,
                "active_challenge": active,
                "expired": isinstance(exp_at, datetime) and exp_at <= now,
            }
        return out
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--email")
    parser.add_argument("--org-id")
    parser.add_argument("--agent-id")
    parser.add_argument("--challenge-id")
    parser.add_argument("--local-db")
    args = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(
                _probe(
                    args.email,
                    args.org_id,
                    args.agent_id,
                    args.challenge_id,
                    local_db=args.local_db,
                )
            ),
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()
