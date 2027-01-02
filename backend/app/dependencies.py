"""FastAPI dependencies for authentication and step-up verification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status

from app.auth.security import decode_access_token
from app.auth.service import AuthService
from app.config import Settings
from app.database import ensure_utc, utc_now


@dataclass(frozen=True, slots=True)
class Principal:
    user: dict[str, Any]
    session: dict[str, Any]

    @property
    def user_id(self) -> str:
        return str(self.user["_id"])

    @property
    def session_id(self) -> str:
        return str(self.session["_id"])


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service  # type: ignore[no-any-return]


async def get_current_principal(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> Principal:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    token = header.removeprefix("Bearer ").strip()
    try:
        claims = decode_access_token(settings, token)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
        ) from exc

    repo = request.app.state.auth_repo
    session_doc = await repo.find_session_by_id(str(claims["sid"]))
    now = utc_now()
    if (
        session_doc is None
        or session_doc.get("revoked_at") is not None
        or ensure_utc(session_doc["expires_at"]) <= now
        or session_doc.get("user_id") != claims["sub"]
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or revoked.",
        )

    user_doc = await repo.find_user_by_id(str(claims["sub"]))
    if user_doc is None or user_doc.get("status") != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is not active.",
        )

    return Principal(user=user_doc, session=session_doc)


async def require_recent_auth(
    principal: Annotated[Principal, Depends(get_current_principal)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> Principal:
    reauth_at = principal.session.get("last_reauth_at")
    if reauth_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Recent verification required. Verify with an OTP before continuing."
            ),
        )
    deadline = ensure_utc(reauth_at) + timedelta(
        minutes=settings.auth_step_up_max_age_minutes
    )
    if deadline <= utc_now():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recent verification expired. Verify with an OTP before continuing.",
        )
    return principal
