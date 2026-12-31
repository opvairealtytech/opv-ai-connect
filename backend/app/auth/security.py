"""Cryptographic primitives: OTPs, HMAC digests, Fernet, JWT, CSRF."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from typing import Any

import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings
from app.database import utc_now


class CryptoBox:
    """Fernet encryption for sensitive queued payloads and pending contact changes."""

    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode("utf-8"))

    def encrypt_json(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return self._fernet.encrypt(raw).decode("ascii")

    def decrypt_json(self, token: str) -> dict[str, Any]:
        try:
            raw = self._fernet.decrypt(token.encode("ascii"))
            data = json.loads(raw.decode("utf-8"))
        except (InvalidToken, UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Invalid encrypted payload") from exc
        if not isinstance(data, dict):
            raise ValueError("Invalid encrypted payload structure")
        return data


def hmac_sha256(secret: str, purpose: str, value: str) -> str:
    msg = f"{purpose}:{value}".encode()
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def otp_code_hmac(
    otp_secret: str, challenge_id: str, identity_hash: str, code: str
) -> str:
    return hmac_sha256(otp_secret, "otp_v2", f"{challenge_id}:{identity_hash}:{code}")


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_token_for_refresh(jwt_secret: str, refresh_token: str) -> str:
    return hmac_sha256(jwt_secret, "csrf_v2", refresh_token)


def issue_access_token(
    settings: Settings,
    *,
    user_id: str,
    session_id: str,
) -> tuple[str, int]:
    if settings.auth_jwt_secret is None:
        raise RuntimeError("AUTH_JWT_SECRET is not configured")
    now = utc_now()
    ttl_seconds = settings.auth_access_token_minutes * 60
    exp = now + timedelta(seconds=ttl_seconds)
    payload = {
        "iss": settings.auth_jwt_issuer,
        "aud": settings.auth_jwt_audience,
        "sub": user_id,
        "sid": session_id,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(
        payload,
        settings.auth_jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    return token, ttl_seconds


def decode_access_token(settings: Settings, token: str) -> dict[str, Any]:
    if settings.auth_jwt_secret is None:
        raise RuntimeError("AUTH_JWT_SECRET is not configured")
    try:
        payload = jwt.decode(
            token,
            settings.auth_jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=settings.auth_jwt_issuer,
            audience=settings.auth_jwt_audience,
            options={"require": ["iss", "aud", "sub", "sid", "type", "iat", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise ValueError("Invalid or expired access token") from exc
    if payload.get("type") != "access":
        raise ValueError("Invalid token type")
    return dict(payload)
