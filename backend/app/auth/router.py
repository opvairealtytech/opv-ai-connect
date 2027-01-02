"""FastAPI routes for authentication and health checks."""

from __future__ import annotations

import hmac
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.auth.schemas import (
    AuthTokenResponse,
    CheckEmailRequest,
    CheckEmailResponse,
    ContactChangeCancelRequest,
    ContactChangeChallengeResponse,
    ContactChangeRequest,
    ContactChangeVerifyRequest,
    CsrfResponse,
    LoginHistoryItem,
    LoginOtpRequest,
    OtpChallengeResponse,
    OtpVerifyRequest,
    RegistrationChangeEmailRequest,
    RegistrationDetailsPayload,
    RegistrationDetailsUpdateResponse,
    RegistrationPhoneRequest,
    RegistrationResendRequest,
    RegistrationResumeResponse,
    RegistrationUpdateDetailsRequest,
    SessionItem,
    StepUpRequest,
    UpdateProfileRequest,
    UserProfileResponse,
)
from app.auth.security import csrf_token_for_refresh, generate_opaque_token
from app.auth.service import AuthError, AuthService, RequestContext, SessionTokens
from app.config import Settings
from app.dependencies import (
    Principal,
    get_auth_service,
    get_current_principal,
    get_settings_dep,
    require_recent_auth,
)

auth_router = APIRouter(prefix="/auth", tags=["auth"])
health_router = APIRouter(prefix="/health", tags=["health"])

_REFRESH_COOKIE = "opv_refresh"
_CSRF_COOKIE = "opv_csrf"
_REG_COOKIE = "opv_registration"


def _ctx(request: Request) -> RequestContext:
    ip = request.client.host if request.client else "unknown"
    return RequestContext(
        ip_address=ip,
        user_agent=request.headers.get("User-Agent"),
    )


def _reg_token(request: Request) -> str | None:
    return request.cookies.get(_REG_COOKIE) or request.headers.get(
        "X-Registration-Token"
    )


def _set_registration_cookie(
    response: Response, settings: Settings, token: str
) -> None:
    response.set_cookie(
        key=_REG_COOKIE,
        value=token,
        max_age=settings.auth_registration_token_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.auth_cookie_samesite,
        path=f"{settings.api_prefix}/auth/register",
    )


def _clear_registration_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=_REG_COOKIE,
        path=f"{settings.api_prefix}/auth/register",
    )


def _set_session_cookies(
    response: Response, settings: Settings, tokens: SessionTokens
) -> None:
    max_age = settings.auth_refresh_token_days * 86400
    auth_path = f"{settings.api_prefix}/auth"
    response.set_cookie(
        key=_REFRESH_COOKIE,
        value=tokens.refresh_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.auth_cookie_samesite,
        path=auth_path,
    )
    response.set_cookie(
        key=_CSRF_COOKIE,
        value=tokens.csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.auth_cookie_samesite,
        path=auth_path,
    )


def _clear_session_cookies(response: Response, settings: Settings) -> None:
    auth_path = f"{settings.api_prefix}/auth"
    response.delete_cookie(key=_REFRESH_COOKIE, path=auth_path)
    response.delete_cookie(key=_CSRF_COOKIE, path=auth_path)


def _validate_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("Origin")
    if origin and origin not in settings.cors_origins:
        raise AuthError(403, "Origin not allowed.")


def _validate_csrf_for_authenticated(request: Request, settings: Settings) -> None:
    _validate_origin(request, settings)
    refresh_token = request.cookies.get(_REFRESH_COOKIE)
    csrf_cookie = request.cookies.get(_CSRF_COOKIE)
    csrf_header = request.headers.get("X-CSRF-Token")
    if not refresh_token or not csrf_cookie or not csrf_header:
        raise AuthError(403, "Missing CSRF token.")
    assert settings.auth_jwt_secret is not None
    expected = csrf_token_for_refresh(
        settings.auth_jwt_secret.get_secret_value(), refresh_token
    )
    if not hmac.compare_digest(csrf_cookie, csrf_header) or not hmac.compare_digest(
        csrf_header, expected
    ):
        raise AuthError(403, "Invalid CSRF token.")


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@health_router.get("/live")
async def health_live() -> dict[str, str]:
    return {"status": "alive"}


@health_router.get("/database")
async def health_database(request: Request) -> dict[str, str]:
    db = request.app.state.mongo_database
    if db is None:
        raise AuthError(503, "Database is not enabled.")
    await db.ping()
    return {"status": "connected"}


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


@auth_router.post("/register/check-email", response_model=CheckEmailResponse)
async def check_email(
    payload: CheckEmailRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> CheckEmailResponse:
    return await service.check_registration_email(payload.email, _ctx(request))


@auth_router.post("/register/start", response_model=OtpChallengeResponse)
async def register_start(
    payload: RegistrationDetailsPayload,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> OtpChallengeResponse:
    result, reg_token = await service.start_registration(payload, _ctx(request))
    _set_registration_cookie(response, settings, reg_token)
    return result


@auth_router.get("/register/resume", response_model=RegistrationResumeResponse)
@auth_router.post("/register/resume", response_model=RegistrationResumeResponse)
async def register_resume(
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> RegistrationResumeResponse:
    return await service.resume_registration(_reg_token(request))


@auth_router.post(
    "/register/verify-email", response_model=RegistrationDetailsUpdateResponse
)
async def register_verify_email(
    payload: OtpVerifyRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> RegistrationDetailsUpdateResponse:
    return await service.verify_registration_email(
        reg_token=_reg_token(request),
        challenge_id=payload.challenge_id,
        code=payload.code,
    )


@auth_router.put("/register/details", response_model=RegistrationDetailsUpdateResponse)
async def register_update_details(
    payload: RegistrationUpdateDetailsRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> RegistrationDetailsUpdateResponse:
    return await service.update_registration_details(
        reg_token=_reg_token(request),
        payload=payload,
    )


@auth_router.post("/register/change-email", response_model=OtpChallengeResponse)
async def register_change_email(
    payload: RegistrationChangeEmailRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpChallengeResponse:
    return await service.change_registration_email(
        reg_token=_reg_token(request),
        payload=payload,
        ctx=_ctx(request),
    )


@auth_router.post("/register/phone", response_model=OtpChallengeResponse)
@auth_router.post("/register/change-phone", response_model=OtpChallengeResponse)
async def register_phone(
    payload: RegistrationPhoneRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpChallengeResponse:
    return await service.request_registration_phone_otp(
        reg_token=_reg_token(request),
        payload=payload,
        ctx=_ctx(request),
    )


@auth_router.post("/register/resend", response_model=OtpChallengeResponse)
async def register_resend(
    payload: RegistrationResendRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpChallengeResponse:
    return await service.resend_registration_otp(
        reg_token=_reg_token(request),
        channel=payload.channel,
        ctx=_ctx(request),
    )


@auth_router.post("/register/verify-phone", response_model=AuthTokenResponse)
async def register_verify_phone(
    payload: OtpVerifyRequest,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> AuthTokenResponse:
    tokens = await service.verify_registration_phone_and_complete(
        reg_token=_reg_token(request),
        challenge_id=payload.challenge_id,
        code=payload.code,
        ctx=_ctx(request),
    )
    _clear_registration_cookie(response, settings)
    _set_session_cookies(response, settings, tokens)
    return tokens.response


# ---------------------------------------------------------------------------
# Login & Session Lifecycle
# ---------------------------------------------------------------------------


@auth_router.post("/login/request-otp", response_model=OtpChallengeResponse)
async def login_request_otp(
    payload: LoginOtpRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpChallengeResponse:
    return await service.request_login_otp(payload, _ctx(request))


@auth_router.post("/login/verify-otp", response_model=AuthTokenResponse)
async def login_verify_otp(
    payload: OtpVerifyRequest,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> AuthTokenResponse:
    tokens = await service.verify_login_otp(
        challenge_id=payload.challenge_id,
        code=payload.code,
        ctx=_ctx(request),
    )
    _set_session_cookies(response, settings, tokens)
    return tokens.response


@auth_router.post("/csrf", response_model=CsrfResponse)
async def csrf_bootstrap(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> CsrfResponse:
    refresh_token = request.cookies.get(_REFRESH_COOKIE)
    if refresh_token and settings.auth_jwt_secret is not None:
        token = csrf_token_for_refresh(
            settings.auth_jwt_secret.get_secret_value(), refresh_token
        )
    else:
        token = generate_opaque_token()
    response.set_cookie(
        key=_CSRF_COOKIE,
        value=token,
        max_age=settings.auth_refresh_token_days * 86400,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.auth_cookie_samesite,
        path=f"{settings.api_prefix}/auth",
    )
    return CsrfResponse(csrf_token=token)


@auth_router.post("/refresh", response_model=AuthTokenResponse)
async def refresh_session(
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> AuthTokenResponse:
    _validate_origin(request, settings)
    tokens = await service.refresh_session(
        refresh_token=request.cookies.get(_REFRESH_COOKIE),
        csrf_cookie=request.cookies.get(_CSRF_COOKIE),
        csrf_header=request.headers.get("X-CSRF-Token"),
    )
    _set_session_cookies(response, settings, tokens)
    return tokens.response


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> None:
    _validate_csrf_for_authenticated(request, settings)
    await service.logout(
        user_id=principal.user_id,
        session_id=principal.session_id,
        ctx=_ctx(request),
    )
    _clear_session_cookies(response, settings)


@auth_router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> None:
    _validate_csrf_for_authenticated(request, settings)
    await service.logout_all(
        user_id=principal.user_id,
        user_email=str(principal.user["email"]),
        ctx=_ctx(request),
    )
    _clear_session_cookies(response, settings)


# ---------------------------------------------------------------------------
# Profile, Sessions, History, Step-Up, Contact Change
# ---------------------------------------------------------------------------


@auth_router.get("/me", response_model=UserProfileResponse)
async def get_me(
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserProfileResponse:
    return service.build_profile(principal.user, principal.session)


@auth_router.put("/me", response_model=UserProfileResponse)
@auth_router.patch("/me", response_model=UserProfileResponse)
async def update_me(
    payload: UpdateProfileRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserProfileResponse:
    return await service.update_profile(
        user_id=principal.user_id,
        session_doc=principal.session,
        payload=payload,
        ctx=_ctx(request),
    )


@auth_router.get("/sessions", response_model=list[SessionItem])
async def list_sessions(
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> list[SessionItem]:
    return await service.list_sessions(
        user_id=principal.user_id,
        current_session_id=principal.session_id,
    )


@auth_router.post(
    "/sessions/{session_id}/revoke", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_session(
    session_id: str,
    request: Request,
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> None:
    await service.revoke_session(
        user_id=principal.user_id,
        user_email=str(principal.user["email"]),
        target_session_id=session_id,
        ctx=_ctx(request),
    )


@auth_router.get("/login-history", response_model=list[LoginHistoryItem])
async def login_history(
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> list[LoginHistoryItem]:
    return await service.list_login_history(principal.user_id)


@auth_router.post("/step-up/request-otp", response_model=OtpChallengeResponse)
async def step_up_request_otp(
    payload: StepUpRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpChallengeResponse:
    return await service.request_step_up_otp(
        user=principal.user,
        channel=payload.channel,
        ctx=_ctx(request),
    )


@auth_router.post("/step-up/verify-otp")
async def step_up_verify_otp(
    payload: OtpVerifyRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> dict[str, datetime]:
    valid_until = await service.verify_step_up_otp(
        user_id=principal.user_id,
        session_id=principal.session_id,
        challenge_id=payload.challenge_id,
        code=payload.code,
        ctx=_ctx(request),
    )
    return {"recent_auth_valid_until": valid_until}


@auth_router.post(
    "/contact-change/request", response_model=ContactChangeChallengeResponse
)
async def contact_change_request(
    payload: ContactChangeRequest,
    request: Request,
    principal: Annotated[Principal, Depends(require_recent_auth)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ContactChangeChallengeResponse:
    return await service.request_contact_change(
        user=principal.user,
        payload=payload,
        ctx=_ctx(request),
    )


@auth_router.post("/contact-change/verify", response_model=UserProfileResponse)
async def contact_change_verify(
    payload: ContactChangeVerifyRequest,
    request: Request,
    principal: Annotated[Principal, Depends(require_recent_auth)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserProfileResponse:
    return await service.verify_contact_change(
        user=principal.user,
        current_session_id=principal.session_id,
        payload=payload,
        ctx=_ctx(request),
    )


@auth_router.post("/contact-change/cancel", status_code=status.HTTP_204_NO_CONTENT)
async def contact_change_cancel(
    payload: ContactChangeCancelRequest,
    principal: Annotated[Principal, Depends(get_current_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> None:
    await service.cancel_contact_change(
        user_id=principal.user_id,
        request_id=payload.request_id,
    )
