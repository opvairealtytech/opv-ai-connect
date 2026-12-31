from datetime import UTC, datetime
from hmac import compare_digest
from typing import Annotated, Literal, TypedDict

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.core.config import Settings
from app.modules.auth.dependencies import (
    get_auth_service,
    get_optional_principal,
    get_required_principal,
)
from app.modules.auth.models import (
    ContactChangePurpose,
    ContactChangeStage,
    OtpChannel,
    OtpPurpose,
)
from app.modules.auth.schemas import (
    AuthTokenResponse,
    ContactChangeRequest,
    ContactChangeResendRequest,
    ContactChangeResponse,
    ContactChangeVerifyRequest,
    CurrentUserResponse,
    LoginHistoryItem,
    LoginHistoryResponse,
    LoginOtpRequest,
    OtpAcceptedResponse,
    RegistrationEligibilityRequest,
    RegistrationEligibilityResponse,
    RegistrationEmailChangeRequest,
    RegistrationOtpRequest,
    RegistrationPhoneChangeRequest,
    RegistrationPhoneOtpRequest,
    RegistrationStatusResponse,
    SessionListResponse,
    SessionResponse,
    StepUpOtpRequest,
    StepUpVerifiedResponse,
    VerifyOtpRequest,
)
from app.modules.auth.service import AuthPrincipal, AuthService, IssuedTokens

router = APIRouter(prefix="/auth", tags=["Authentication"])
REFRESH_COOKIE = "opv_refresh"
CSRF_COOKIE = "opv_csrf"
CSRF_HEADER = "X-CSRF-Token"


def _browser_parameters(*, bootstrap: bool = False) -> dict[str, object]:
    fields = [("cookie", REFRESH_COOKIE), ("cookie", CSRF_COOKIE), ("header", "Origin")]
    if not bootstrap:
        fields.append(("header", CSRF_HEADER))
    return {
        "parameters": [
            {"in": where, "name": name, "required": True, "schema": {"type": "string"}}
            for where, name in fields
        ]
    }


class CsrfResponse(TypedDict):
    csrf_token: str


class NewChallenge(TypedDict):
    operation_id: str
    stage: Literal["new"]
    challenge_id: str


class CompletedChange(TypedDict):
    operation_id: str
    stage: Literal["completed"]


def _client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


def _cookie_path(settings: Settings) -> str:
    return f"{settings.api_prefix}/auth"


def _set_session_cookies(
    response: Response,
    tokens: IssuedTokens,
    settings: Settings,
) -> None:
    if not tokens.refresh_token:
        return
    max_age = max(
        0,
        int((tokens.session.expires_at - datetime.now(UTC)).total_seconds()),
    )
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        max_age=max_age,
        httponly=True,
        secure=True,
        samesite=settings.auth_cookie_samesite,
        path=_cookie_path(settings),
    )
    response.set_cookie(
        CSRF_COOKIE,
        tokens.csrf_token,
        max_age=max_age,
        httponly=False,
        secure=True,
        samesite=settings.auth_cookie_samesite,
        path=_cookie_path(settings),
    )


def _clear_session_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=_cookie_path(settings),
        secure=True,
        httponly=True,
        samesite=settings.auth_cookie_samesite,
    )
    response.delete_cookie(
        CSRF_COOKIE,
        path=_cookie_path(settings),
        secure=True,
        httponly=False,
        samesite=settings.auth_cookie_samesite,
    )


def _validate_csrf(request: Request, settings: Settings, service: AuthService) -> None:
    origin = request.headers.get("origin")
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get(CSRF_HEADER)
    if (
        origin not in settings.cors_origins
        or cookie is None
        or header is None
        or not cookie.isascii()
        or not header.isascii()
        or not compare_digest(cookie, header)
        or not request.cookies.get(REFRESH_COOKIE)
        or not compare_digest(cookie, service.csrf_for(request.cookies[REFRESH_COOKIE]))
    ):
        raise HTTPException(status_code=403, detail="Invalid request origin")


def _token_response(
    tokens: IssuedTokens,
    onboarding_status: str | None = None,
) -> AuthTokenResponse:
    return AuthTokenResponse(
        access_token=tokens.access_token,
        expires_in=tokens.expires_in,
        onboarding_status=onboarding_status or tokens.onboarding_status,
        csrf_token=tokens.csrf_token or None,
    )


@router.post(
    "/register/check-email",
    response_model=RegistrationEligibilityResponse,
)
async def check_registration_email(
    payload: RegistrationEligibilityRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> RegistrationEligibilityResponse:
    eligible = await service.check_registration_email(str(payload.email))
    return RegistrationEligibilityResponse(eligible=eligible)


@router.post(
    "/register/request-otp",
    response_model=OtpAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request a registration verification code",
    openapi_extra={"security": [{}]},
    description=(
        "Starts passwordless registration by email. After email verification, "
        "use channel=phone with the issued Bearer access token to request the "
        "mobile verification code. Responses do not disclose account existence."
    ),
)
async def request_registration_otp(
    payload: RegistrationOtpRequest,
    request: Request,
    principal: Annotated[
        AuthPrincipal | None,
        Depends(get_optional_principal),
    ],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpAcceptedResponse:
    if isinstance(payload, RegistrationPhoneOtpRequest):
        if principal is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        challenge_id = await service.request_registration_phone(
            principal,
            payload,
            client_ip=_client_ip(request),
            request_id=request.state.request_id,
        )
    else:
        challenge_id = await service.request_registration_email(
            payload,
            client_ip=_client_ip(request),
            request_id=request.state.request_id,
        )
    return OtpAcceptedResponse(challenge_id=challenge_id)


@router.post(
    "/register/change-email",
    response_model=OtpAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def change_registration_email(
    payload: RegistrationEmailChangeRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpAcceptedResponse:
    challenge_id = await service.change_registration_email(
        payload,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    return OtpAcceptedResponse(challenge_id=challenge_id)


@router.post(
    "/register/change-phone",
    response_model=OtpAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def change_registration_phone(
    payload: RegistrationPhoneChangeRequest,
    request: Request,
    principal: Annotated[
        AuthPrincipal | None,
        Depends(get_optional_principal),
    ],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpAcceptedResponse:
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    challenge_id = await service.change_registration_phone(
        principal,
        payload,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    return OtpAcceptedResponse(challenge_id=challenge_id)


@router.get(
    "/register/status",
    response_model=RegistrationStatusResponse,
)
async def registration_status(
    principal: Annotated[
        AuthPrincipal | None,
        Depends(get_optional_principal),
    ],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> RegistrationStatusResponse:
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    status_value = await service.get_registration_status(principal)
    return RegistrationStatusResponse.model_validate(status_value)


@router.post(
    "/register/verify-otp",
    response_model=AuthTokenResponse,
    summary="Verify a registration code",
    openapi_extra={"security": [{}]},
    description="Mobile verification requires the registration bearer.",
)
async def verify_registration_otp(
    payload: VerifyOtpRequest,
    request: Request,
    response: Response,
    principal: Annotated[
        AuthPrincipal | None,
        Depends(get_optional_principal),
    ],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthTokenResponse:
    user, tokens, purpose = await service.verify_otp(
        challenge_id=payload.challenge_id,
        code=payload.code,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
        principal=principal,
        allowed_purposes=frozenset(
            {OtpPurpose.REGISTRATION_EMAIL, OtpPurpose.REGISTRATION_PHONE}
        ),
        user_agent=request.headers.get("user-agent"),
    )
    if purpose not in {"registration_email", "registration_phone"} or tokens is None:
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    settings: Settings = request.app.state.settings
    _set_session_cookies(response, tokens, settings)
    return _token_response(tokens, user.onboarding_status.value)


@router.post(
    "/login/request-otp",
    response_model=OtpAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request a passwordless login code",
    description=(
        "Requests a code for a verified email address or E.164 phone number. "
        "The response is account-enumeration resistant."
    ),
)
async def request_login_otp(
    payload: LoginOtpRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpAcceptedResponse:
    challenge_id = await service.request_login(
        payload,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    return OtpAcceptedResponse(challenge_id=challenge_id)


@router.post(
    "/login/verify-otp",
    response_model=AuthTokenResponse,
    summary="Verify a login code",
)
async def verify_login_otp(
    payload: VerifyOtpRequest,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthTokenResponse:
    user, tokens, purpose = await service.verify_otp(
        challenge_id=payload.challenge_id,
        code=payload.code,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
        allowed_purposes=frozenset({OtpPurpose.LOGIN_EMAIL, OtpPurpose.LOGIN_PHONE}),
        user_agent=request.headers.get("user-agent"),
    )
    if purpose not in {"login_email", "login_phone"} or tokens is None:
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    settings: Settings = request.app.state.settings
    _set_session_cookies(response, tokens, settings)
    return _token_response(tokens, user.onboarding_status.value)


@router.post(
    "/csrf",
    openapi_extra=_browser_parameters(bootstrap=True),
    description="Approved Origin and both session cookies required.",
    summary="Recover the current session CSRF value without rotating tokens",
)
async def recover_csrf(
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> CsrfResponse:
    settings: Settings = request.app.state.settings
    if request.headers.get("origin") not in settings.cors_origins:
        raise HTTPException(403, "Invalid request origin")
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise HTTPException(401, "Authentication required")
    value = await service.bootstrap_csrf(token)
    cookie = request.cookies.get(CSRF_COOKIE)
    if not cookie or not cookie.isascii() or not compare_digest(cookie, value):
        raise HTTPException(403, "Invalid CSRF cookie")
    response.headers["Cache-Control"] = "no-store"
    return {"csrf_token": value}


@router.post(
    "/refresh",
    openapi_extra=_browser_parameters(),
    response_model=AuthTokenResponse,
    summary="Rotate the refresh token",
    description="Approved Origin, both cookies and matching X-CSRF-Token required.",
)
async def refresh_session(
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthTokenResponse:
    settings: Settings = request.app.state.settings
    _validate_csrf(request, settings, service)
    token = request.cookies.get(REFRESH_COOKIE)
    if token is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    tokens = await service.refresh(
        token,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    _set_session_cookies(response, tokens, settings)
    return _token_response(tokens)


@router.post(
    "/logout",
    openapi_extra=_browser_parameters(),
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the current session",
    description="Approved Origin, both cookies and matching X-CSRF-Token required.",
)
async def logout(
    request: Request,
    response: Response,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    settings: Settings = request.app.state.settings
    _validate_csrf(request, settings, service)
    await service.revoke_session(
        principal.session.id,
        user_id=principal.user.id,
        request_id=request.state.request_id,
        client_ip=_client_ip(request),
    )
    _clear_session_cookies(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get(
    "/me",
    response_model=CurrentUserResponse,
    summary="Get the current authenticated user",
)
async def get_current_user(
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
) -> CurrentUserResponse:
    user = principal.user
    return CurrentUserResponse(
        id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        phone_number=user.phone_number,
        onboarding_status=user.onboarding_status.value,
    )


@router.get("/sessions", response_model=SessionListResponse)
async def list_sessions(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> SessionListResponse:
    sessions = await service.list_sessions(principal.user.id)
    return SessionListResponse(
        sessions=[
            SessionResponse(
                id=str(session.id),
                created_at=session.created_at,
                last_used_at=session.last_used_at,
                expires_at=session.expires_at,
                current=session.id == principal.session.id,
                device_type=session.device_type,
                browser_name=session.browser_name,
                browser_version=session.browser_version,
                os_name=session.os_name,
                os_version=session.os_version,
            )
            for session in sessions
        ]
    )


@router.post("/sessions/{session_id}/revoke", status_code=204)
async def revoke_session(
    session_id: str,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    if not ObjectId.is_valid(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    revoked = await service.revoke_session_for_user(
        ObjectId(session_id),
        user_id=principal.user.id,
        request_id=request.state.request_id,
        client_ip=_client_ip(request),
    )
    if not revoked:
        raise HTTPException(status_code=404, detail="Session not found")
    return Response(status_code=204)


@router.post("/logout-all", status_code=204)
async def logout_all(
    request: Request,
    response: Response,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    await service.revoke_all_sessions(
        principal.user.id,
        request_id=request.state.request_id,
        client_ip=_client_ip(request),
    )
    settings: Settings = request.app.state.settings
    _clear_session_cookies(response, settings)
    response.status_code = 204
    return response


@router.get("/login-history", response_model=LoginHistoryResponse)
async def login_history(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
    limit: int = 20,
    offset: int = 0,
) -> LoginHistoryResponse:
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(status_code=422, detail="Invalid pagination")
    events = await service.list_login_history(
        principal.user.id,
        limit=limit,
        offset=offset,
    )
    return LoginHistoryResponse(
        items=[
            LoginHistoryItem(
                event_type=event.event_type.value,
                outcome=event.outcome,
                channel=event.channel,
                timestamp=event.created_at,
                device_type=event.device_type,
                browser_name=event.browser_name,
                browser_version=event.browser_version,
                os_name=event.os_name,
                os_version=event.os_version,
            )
            for event in events
        ],
        limit=limit,
        offset=offset,
    )


@router.post("/contact-change/request", response_model=ContactChangeResponse)
async def request_contact_change(
    payload: ContactChangeRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ContactChangeResponse:
    purpose = (
        ContactChangePurpose.EMAIL
        if payload.purpose == "email"
        else ContactChangePurpose.MOBILE
    )
    operation_id, challenge_id = await service.request_contact_change(
        principal=principal,
        purpose=purpose,
        new_identity=payload.new_identity,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    return ContactChangeResponse(
        operation_id=operation_id,
        challenge_id=challenge_id,
        stage="existing",
    )


@router.post("/contact-change/verify")
async def verify_contact_change(
    payload: ContactChangeVerifyRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> NewChallenge | CompletedChange:
    stage, continuation = await service.verify_contact_change_by_challenge(
        principal=principal,
        operation_id=payload.operation_id,
        challenge_id=payload.challenge_id,
        code=payload.code,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    if stage is ContactChangeStage.EXISTING and continuation:
        return {
            "operation_id": payload.operation_id,
            "stage": "new",
            "challenge_id": continuation,
        }
    return {"operation_id": payload.operation_id, "stage": "completed"}


@router.post("/contact-change/resend", response_model=ContactChangeResponse)
async def resend_contact_change(
    payload: ContactChangeResendRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ContactChangeResponse:
    purpose = (
        ContactChangePurpose.EMAIL
        if payload.purpose == "email"
        else ContactChangePurpose.MOBILE
    )
    stage = (
        ContactChangeStage.EXISTING
        if payload.stage == "existing"
        else ContactChangeStage.NEW
    )
    challenge_id = await service.resend_contact_change(
        principal=principal,
        operation_id=payload.operation_id,
        stage=stage,
        purpose=purpose,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    return ContactChangeResponse(
        operation_id=payload.operation_id,
        challenge_id=challenge_id,
        stage=payload.stage,
    )


@router.post("/contact-change/cancel", status_code=204)
async def cancel_contact_change(
    operation_id: str,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    await service.cancel_contact_change(
        principal=principal,
        operation_id=operation_id,
        request_id=request.state.request_id,
        client_ip=_client_ip(request),
    )
    return Response(status_code=204)


@router.post(
    "/step-up/request-otp",
    response_model=OtpAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request a step-up reauthentication code",
)
async def request_step_up_otp(
    payload: StepUpOtpRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> OtpAcceptedResponse:
    channel = OtpChannel.EMAIL if payload.channel == "email" else OtpChannel.PHONE
    challenge_id = await service.request_step_up_otp(
        principal=principal,
        channel=channel,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    return OtpAcceptedResponse(challenge_id=challenge_id)


@router.post(
    "/step-up/verify-otp",
    response_model=StepUpVerifiedResponse,
    summary="Verify a step-up reauthentication code for the current session",
)
async def verify_step_up_otp(
    payload: VerifyOtpRequest,
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_required_principal)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> StepUpVerifiedResponse:
    updated_session = await service.verify_step_up_otp(
        principal=principal,
        challenge_id=payload.challenge_id,
        code=payload.code,
        client_ip=_client_ip(request),
        request_id=request.state.request_id,
    )
    assert updated_session.last_reauthenticated_at is not None
    return StepUpVerifiedResponse(
        last_reauthenticated_at=updated_session.last_reauthenticated_at
    )
