from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings
from app.db.base import utc_now
from app.db.dependencies import get_database
from app.db.repository import Database
from app.modules.auth.service import AuthPrincipal, AuthService
from app.modules.users.models import OnboardingStatus

bearer_scheme = HTTPBearer(auto_error=False)


def get_auth_service(
    request: Request,
    database: Annotated[Database, Depends(get_database)],
) -> AuthService:
    settings: Settings = request.app.state.settings
    if not settings.auth_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is unavailable",
        )
    return AuthService(
        database,
        settings,
        email_provider=request.app.state.auth_email_provider,
        sms_provider=request.app.state.auth_sms_provider,
        logger=request.app.state.logger,
    )


async def get_optional_principal(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthPrincipal | None:
    if credentials is None:
        return None
    return await service.authenticate_access_token(credentials.credentials)


async def get_required_principal(
    principal: Annotated[
        AuthPrincipal | None,
        Depends(get_optional_principal),
    ],
) -> AuthPrincipal:
    if principal is None or principal.scope == "registration":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return principal


async def get_completed_principal(
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
) -> AuthPrincipal:
    if principal.user.onboarding_status is not OnboardingStatus.COMPLETED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Customer onboarding is incomplete",
        )
    return principal


def require_recent_auth(
    max_age_minutes: int = 15,
) -> Callable[[AuthPrincipal], Awaitable[AuthPrincipal]]:
    """Require recent login or step-up reauthentication for sensitive routes.

    Uses ``last_reauthenticated_at`` when present, falling back to
    ``session.created_at``. Token refresh never updates either timestamp.
    """

    async def _dependency(
        principal: Annotated[AuthPrincipal, Depends(get_completed_principal)],
    ) -> AuthPrincipal:
        auth_time = principal.session.last_reauthenticated_at or (
            principal.session.created_at
        )
        if utc_now() - auth_time > timedelta(minutes=max_age_minutes):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Recent authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return principal

    return _dependency


__all__ = [
    "bearer_scheme",
    "get_auth_service",
    "get_completed_principal",
    "get_optional_principal",
    "get_required_principal",
    "require_recent_auth",
]
