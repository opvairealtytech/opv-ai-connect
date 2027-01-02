"""Authentication business logic: registration, login, profile, sessions."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from app.auth.models import (
    OtpChannel,
    OtpPurpose,
    normalize_email,
    normalize_phone_number,
    summarize_device,
)
from app.auth.repository import AuthRepository
from app.auth.schemas import (
    AuthTokenResponse,
    CheckEmailResponse,
    ContactChangeChallengeResponse,
    ContactChangeRequest,
    ContactChangeVerifyRequest,
    LoginHistoryItem,
    LoginOtpRequest,
    OtpChallengeResponse,
    RegistrationChangeEmailRequest,
    RegistrationDetailsPayload,
    RegistrationDetailsUpdateResponse,
    RegistrationPhoneRequest,
    RegistrationResumeResponse,
    RegistrationUpdateDetailsRequest,
    SessionItem,
    UpdateProfileRequest,
    UserProfileResponse,
)
from app.auth.security import (
    CryptoBox,
    csrf_token_for_refresh,
    generate_opaque_token,
    generate_otp_code,
    hmac_sha256,
    issue_access_token,
    otp_code_hmac,
)
from app.communication.service import CommunicationService
from app.config import Settings
from app.database import MongoDatabase, ensure_utc, utc_now


class AuthError(Exception):
    """Safe, user-facing authentication error."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class RequestContext:
    ip_address: str
    user_agent: str | None


@dataclass(frozen=True, slots=True)
class SessionTokens:
    response: AuthTokenResponse
    refresh_token: str
    csrf_token: str


class AuthService:
    """Cohesive authentication service with zero legacy complexity."""

    def __init__(
        self,
        *,
        settings: Settings,
        database: MongoDatabase,
        repo: AuthRepository,
        comm: CommunicationService,
        crypto: CryptoBox,
    ) -> None:
        self._settings = settings
        self._db = database
        self._repo = repo
        self._comm = comm
        self._crypto = crypto

    @property
    def _jwt_secret(self) -> str:
        assert self._settings.auth_jwt_secret is not None
        return self._settings.auth_jwt_secret.get_secret_value()

    @property
    def _otp_secret(self) -> str:
        assert self._settings.auth_otp_secret is not None
        return self._settings.auth_otp_secret.get_secret_value()

    def _identity_hash(self, normalized_value: str) -> str:
        return hmac_sha256(self._otp_secret, "identity_v2", normalized_value)

    def _token_hash(self, raw_token: str) -> str:
        return hmac_sha256(self._jwt_secret, "token_v2", raw_token)

    def _ip_hash(self, ip: str) -> str:
        return hmac_sha256(self._otp_secret, "ip_v2", ip or "unknown")

    async def _enforce_rate_limit(
        self, *, ip: str, identity_hash: str | None = None
    ) -> None:
        window = self._settings.auth_rate_limit_window_seconds
        ip_ok = await self._repo.increment_rate_limit(
            key=f"ip:{self._ip_hash(ip)}",
            limit=self._settings.auth_rate_limit_ip_max,
            window_seconds=window,
        )
        if not ip_ok:
            raise AuthError(429, "Too many requests. Please wait before trying again.")
        if identity_hash is not None:
            id_ok = await self._repo.increment_rate_limit(
                key=f"id:{identity_hash}",
                limit=self._settings.auth_rate_limit_identity_max,
                window_seconds=window,
            )
            if not id_ok:
                raise AuthError(
                    429,
                    "Too many verification requests. Please wait before trying again.",
                )

    async def _issue_otp_challenge(
        self,
        *,
        purpose: OtpPurpose,
        channel: OtpChannel,
        recipient: str,
        identity_hash: str,
        ctx: RequestContext,
        pending_registration_id: str | None = None,
        user_id: str | None = None,
        contact_change_id: str | None = None,
    ) -> tuple[str, int, int]:
        now = utc_now()
        ttl = self._settings.auth_otp_ttl_seconds
        cooldown = self._settings.auth_otp_resend_cooldown_seconds
        expires_at = now + timedelta(seconds=ttl)
        resend_available_at = now + timedelta(seconds=cooldown)
        challenge_id = str(uuid4())
        code = generate_otp_code()
        code_hash = otp_code_hmac(self._otp_secret, challenge_id, identity_hash, code)

        await self._repo.create_otp_challenge(
            {
                "_id": challenge_id,
                "purpose": purpose.value,
                "channel": channel.value,
                "identity_hash": identity_hash,
                "code_hmac": code_hash,
                "attempts": 0,
                "max_attempts": self._settings.auth_otp_max_attempts,
                "resend_count": 0,
                "resend_available_at": resend_available_at,
                "consumed_at": None,
                "invalidated_at": None,
                "pending_registration_id": pending_registration_id,
                "user_id": user_id,
                "contact_change_id": contact_change_id,
                "ip_hash": self._ip_hash(ctx.ip_address),
                "user_agent": (ctx.user_agent or "")[:256] or None,
                "created_at": now,
                "expires_at": expires_at,
            }
        )
        await self._comm.enqueue_otp(
            channel=channel,
            purpose=purpose,
            recipient=recipient,
            code=code,
            challenge_id=challenge_id,
            resend_count=0,
            expires_at=expires_at,
        )
        return challenge_id, ttl, cooldown

    async def _verify_and_consume_otp(
        self,
        *,
        challenge_id: str,
        purpose: OtpPurpose,
        code: str,
        session: Any = None,
    ) -> dict[str, Any]:
        challenge = await self._repo.find_otp_challenge(challenge_id)
        if challenge is None or challenge["purpose"] != purpose.value:
            raise AuthError(422, "Invalid or expired verification code.")
        if (
            challenge.get("consumed_at") is not None
            or challenge.get("invalidated_at") is not None
        ):
            raise AuthError(
                422, "This verification code is no longer valid. Request a new code."
            )
        if ensure_utc(challenge["expires_at"]) <= utc_now():
            raise AuthError(422, "Verification code has expired. Request a new code.")
        if int(challenge["attempts"]) >= int(challenge["max_attempts"]):
            raise AuthError(
                429, "Too many incorrect attempts. Request a new verification code."
            )

        expected = otp_code_hmac(
            self._otp_secret,
            challenge_id,
            str(challenge["identity_hash"]),
            code,
        )
        if not hmac.compare_digest(str(challenge["code_hmac"]), expected):
            await self._repo.increment_otp_attempts(challenge_id)
            raise AuthError(422, "Incorrect verification code. Please try again.")

        consumed = await self._repo.consume_otp_challenge(
            challenge_id=challenge_id,
            purpose=purpose.value,
            max_attempts=int(challenge["max_attempts"]),
            session=session,
        )
        if consumed is None:
            raise AuthError(
                422, "This verification code has already been used or expired."
            )
        return consumed

    async def _create_session_tokens(
        self,
        *,
        user_id: str,
        ctx: RequestContext,
        session: Any = None,
    ) -> SessionTokens:
        now = utc_now()
        session_id = str(uuid4())
        refresh_token = generate_opaque_token()
        refresh_hash = self._token_hash(refresh_token)
        expires_at = now + timedelta(days=self._settings.auth_refresh_token_days)

        await self._repo.create_session(
            {
                "_id": session_id,
                "user_id": user_id,
                "refresh_token_hash": refresh_hash,
                "device_label": summarize_device(ctx.user_agent),
                "user_agent": (ctx.user_agent or "")[:256] or None,
                "ip_hash": self._ip_hash(ctx.ip_address),
                "revoked_at": None,
                "revoke_reason": None,
                "last_seen_at": now,
                "last_reauth_at": now,
                "created_at": now,
                "expires_at": expires_at,
            },
            session=session,
        )
        access_token, expires_in = issue_access_token(
            self._settings, user_id=user_id, session_id=session_id
        )
        csrf_token = csrf_token_for_refresh(self._jwt_secret, refresh_token)
        return SessionTokens(
            response=AuthTokenResponse(
                access_token=access_token,
                expires_in=expires_in,
                csrf_token=csrf_token,
            ),
            refresh_token=refresh_token,
            csrf_token=csrf_token,
        )

    # ------------------------------------------------------------------
    # Registration (Steps 1 - 5 + Recovery)
    # ------------------------------------------------------------------

    async def check_registration_email(
        self, email: str, ctx: RequestContext
    ) -> CheckEmailResponse:
        normalized = normalize_email(email)
        email_hash = self._identity_hash(normalized)
        await self._enforce_rate_limit(ip=ctx.ip_address, identity_hash=email_hash)
        existing = await self._repo.find_user_by_email_hash(email_hash)
        if existing is not None:
            return CheckEmailResponse(
                eligible=False,
                message="This email already exists. Use another email or log in.",
            )
        return CheckEmailResponse(eligible=True)

    async def start_registration(
        self, payload: RegistrationDetailsPayload, ctx: RequestContext
    ) -> tuple[OtpChallengeResponse, str]:
        email_hash = self._identity_hash(payload.email)
        await self._enforce_rate_limit(ip=ctx.ip_address, identity_hash=email_hash)
        if await self._repo.find_user_by_email_hash(email_hash) is not None:
            raise AuthError(
                409, "This email already exists. Use another email or log in."
            )

        now = utc_now()
        reg_id = str(uuid4())
        reg_token = generate_opaque_token()
        reg_expires = now + timedelta(
            minutes=self._settings.auth_registration_token_minutes
        )

        await self._repo.create_pending_registration(
            {
                "_id": reg_id,
                "registration_token_hash": self._token_hash(reg_token),
                "email": payload.email,
                "email_hash": email_hash,
                "first_name": payload.first_name,
                "last_name": payload.last_name,
                "country_code": payload.country_code,
                "company_website": payload.company_website,
                "marketing_consent": payload.marketing_consent,
                "terms_accepted_at": now,
                "terms_version": self._settings.auth_terms_version,
                "email_verified": False,
                "email_verified_at": None,
                "phone_number": None,
                "phone_hash": None,
                "phone_verified": False,
                "phone_verified_at": None,
                "email_challenge_id": None,
                "phone_challenge_id": None,
                "created_at": now,
                "updated_at": now,
                "expires_at": reg_expires,
            }
        )
        challenge_id, ttl, cooldown = await self._issue_otp_challenge(
            purpose=OtpPurpose.REGISTRATION_EMAIL,
            channel=OtpChannel.EMAIL,
            recipient=payload.email,
            identity_hash=email_hash,
            ctx=ctx,
            pending_registration_id=reg_id,
        )
        await self._repo.update_pending_registration(
            reg_id, {"email_challenge_id": challenge_id}
        )
        return (
            OtpChallengeResponse(
                challenge_id=challenge_id,
                channel=OtpChannel.EMAIL,
                expires_in=ttl,
                resend_available_in=cooldown,
            ),
            reg_token,
        )

    async def _require_pending_registration(
        self, reg_token: str | None
    ) -> dict[str, Any]:
        if not reg_token:
            raise AuthError(
                401, "Registration session not found or expired. Please start again."
            )
        doc = await self._repo.find_pending_registration_by_token_hash(
            self._token_hash(reg_token)
        )
        if doc is None:
            raise AuthError(401, "Registration session expired. Please start again.")
        return doc

    async def resume_registration(
        self, reg_token: str | None
    ) -> RegistrationResumeResponse:
        doc = await self._require_pending_registration(reg_token)
        if doc.get("email_verified"):
            if doc.get("phone_challenge_id"):
                step = "phone-code"
                active_challenge_id = doc["phone_challenge_id"]
            else:
                step = "phone"
                active_challenge_id = None
        else:
            step = "email-code"
            active_challenge_id = doc.get("email_challenge_id")

        resend_available_in = 0
        if active_challenge_id:
            ch = await self._repo.find_otp_challenge(str(active_challenge_id))
            if ch and ch.get("resend_available_at"):
                remaining = int(
                    (ensure_utc(ch["resend_available_at"]) - utc_now()).total_seconds()
                )
                resend_available_in = max(0, remaining)

        return RegistrationResumeResponse(
            step=step,
            email=str(doc["email"]),
            first_name=str(doc["first_name"]),
            last_name=str(doc["last_name"]),
            country_code=str(doc["country_code"]),
            company_website=str(doc["company_website"]),
            marketing_consent=bool(doc["marketing_consent"]),
            email_verified=bool(doc["email_verified"]),
            phone_number=doc.get("phone_number"),
            phone_verified=bool(doc["phone_verified"]),
            email_challenge_id=doc.get("email_challenge_id"),
            phone_challenge_id=doc.get("phone_challenge_id"),
            resend_available_in=resend_available_in,
        )

    async def verify_registration_email(
        self,
        *,
        reg_token: str | None,
        challenge_id: str,
        code: str,
    ) -> RegistrationDetailsUpdateResponse:
        doc = await self._require_pending_registration(reg_token)
        consumed = await self._verify_and_consume_otp(
            challenge_id=challenge_id,
            purpose=OtpPurpose.REGISTRATION_EMAIL,
            code=code,
        )
        if consumed.get("pending_registration_id") != doc["_id"]:
            raise AuthError(422, "Verification code does not match this registration.")
        await self._repo.update_pending_registration(
            str(doc["_id"]),
            {
                "email_verified": True,
                "email_verified_at": utc_now(),
                "email_challenge_id": None,
            },
        )
        return RegistrationDetailsUpdateResponse(email_verified=True)

    async def update_registration_details(
        self,
        *,
        reg_token: str | None,
        payload: RegistrationUpdateDetailsRequest,
    ) -> RegistrationDetailsUpdateResponse:
        doc = await self._require_pending_registration(reg_token)
        updated = await self._repo.update_pending_registration(
            str(doc["_id"]),
            {
                "first_name": payload.first_name,
                "last_name": payload.last_name,
                "country_code": payload.country_code,
                "company_website": payload.company_website,
                "marketing_consent": payload.marketing_consent,
            },
        )
        return RegistrationDetailsUpdateResponse(
            email_verified=bool(updated and updated.get("email_verified"))
        )

    async def change_registration_email(
        self,
        *,
        reg_token: str | None,
        payload: RegistrationChangeEmailRequest,
        ctx: RequestContext,
    ) -> OtpChallengeResponse:
        doc = await self._require_pending_registration(reg_token)
        email_hash = self._identity_hash(payload.email)
        await self._enforce_rate_limit(ip=ctx.ip_address, identity_hash=email_hash)
        if await self._repo.find_user_by_email_hash(email_hash) is not None:
            raise AuthError(
                409, "This email already exists. Use another email or log in."
            )

        reg_id = str(doc["_id"])
        await self._repo.invalidate_challenges_for_registration(
            pending_registration_id=reg_id,
            purpose=OtpPurpose.REGISTRATION_EMAIL.value,
        )
        challenge_id, ttl, cooldown = await self._issue_otp_challenge(
            purpose=OtpPurpose.REGISTRATION_EMAIL,
            channel=OtpChannel.EMAIL,
            recipient=payload.email,
            identity_hash=email_hash,
            ctx=ctx,
            pending_registration_id=reg_id,
        )
        await self._repo.update_pending_registration(
            reg_id,
            {
                "email": payload.email,
                "email_hash": email_hash,
                "email_verified": False,
                "email_verified_at": None,
                "email_challenge_id": challenge_id,
            },
        )
        return OtpChallengeResponse(
            challenge_id=challenge_id,
            channel=OtpChannel.EMAIL,
            expires_in=ttl,
            resend_available_in=cooldown,
        )

    async def request_registration_phone_otp(
        self,
        *,
        reg_token: str | None,
        payload: RegistrationPhoneRequest,
        ctx: RequestContext,
    ) -> OtpChallengeResponse:
        doc = await self._require_pending_registration(reg_token)
        if not doc.get("email_verified"):
            raise AuthError(
                403, "Verify your email address before adding a mobile number."
            )

        try:
            e164 = normalize_phone_number(payload.phone_number, payload.country_code)
        except ValueError as exc:
            raise AuthError(422, str(exc)) from exc

        phone_hash = self._identity_hash(e164)
        await self._enforce_rate_limit(ip=ctx.ip_address, identity_hash=phone_hash)
        if await self._repo.find_user_by_phone_hash(phone_hash) is not None:
            raise AuthError(
                409, "This mobile number already exists. Use another number or log in."
            )

        reg_id = str(doc["_id"])
        await self._repo.invalidate_challenges_for_registration(
            pending_registration_id=reg_id,
            purpose=OtpPurpose.REGISTRATION_PHONE.value,
        )
        challenge_id, ttl, cooldown = await self._issue_otp_challenge(
            purpose=OtpPurpose.REGISTRATION_PHONE,
            channel=OtpChannel.PHONE,
            recipient=e164,
            identity_hash=phone_hash,
            ctx=ctx,
            pending_registration_id=reg_id,
        )
        await self._repo.update_pending_registration(
            reg_id,
            {
                "phone_number": e164,
                "phone_hash": phone_hash,
                "phone_verified": False,
                "phone_verified_at": None,
                "phone_challenge_id": challenge_id,
            },
        )
        return OtpChallengeResponse(
            challenge_id=challenge_id,
            channel=OtpChannel.PHONE,
            expires_in=ttl,
            resend_available_in=cooldown,
        )

    async def resend_registration_otp(
        self,
        *,
        reg_token: str | None,
        channel: OtpChannel,
        ctx: RequestContext,
    ) -> OtpChallengeResponse:
        doc = await self._require_pending_registration(reg_token)
        if channel == OtpChannel.EMAIL:
            challenge_id = doc.get("email_challenge_id")
            recipient = str(doc["email"])
            purpose = OtpPurpose.REGISTRATION_EMAIL
        else:
            challenge_id = doc.get("phone_challenge_id")
            recipient = str(doc.get("phone_number") or "")
            purpose = OtpPurpose.REGISTRATION_PHONE

        if not challenge_id or not recipient:
            raise AuthError(422, "No active verification challenge to resend.")
        ch = await self._repo.find_otp_challenge(str(challenge_id))
        if ch is None or ch.get("consumed_at") or ch.get("invalidated_at"):
            raise AuthError(422, "Verification challenge is no longer active.")

        now = utc_now()
        if ensure_utc(ch["resend_available_at"]) > now:
            wait = max(
                1, int((ensure_utc(ch["resend_available_at"]) - now).total_seconds())
            )
            raise AuthError(
                429, f"Please wait {wait} seconds before requesting another code."
            )

        identity_hash = str(ch["identity_hash"])
        await self._enforce_rate_limit(ip=ctx.ip_address, identity_hash=identity_hash)

        ttl = self._settings.auth_otp_ttl_seconds
        cooldown = self._settings.auth_otp_resend_cooldown_seconds
        expires_at = now + timedelta(seconds=ttl)
        resend_available_at = now + timedelta(seconds=cooldown)
        code = generate_otp_code()
        code_hash = otp_code_hmac(
            self._otp_secret, str(challenge_id), identity_hash, code
        )

        updated = await self._repo.refresh_otp_challenge_for_resend(
            challenge_id=str(challenge_id),
            code_hmac=code_hash,
            resend_available_at=resend_available_at,
            expires_at=expires_at,
        )
        if updated is None:
            raise AuthError(422, "Verification challenge is no longer active.")

        await self._comm.enqueue_otp(
            channel=channel,
            purpose=purpose,
            recipient=recipient,
            code=code,
            challenge_id=str(challenge_id),
            resend_count=int(updated["resend_count"]),
            expires_at=expires_at,
        )
        return OtpChallengeResponse(
            challenge_id=str(challenge_id),
            channel=channel,
            expires_in=ttl,
            resend_available_in=cooldown,
        )

    async def verify_registration_phone_and_complete(
        self,
        *,
        reg_token: str | None,
        challenge_id: str,
        code: str,
        ctx: RequestContext,
    ) -> SessionTokens:
        doc = await self._require_pending_registration(reg_token)
        if (
            not doc.get("email_verified")
            or not doc.get("phone_number")
            or not doc.get("phone_hash")
        ):
            raise AuthError(403, "Complete email verification and mobile entry first.")

        reg_id = str(doc["_id"])
        user_id = str(uuid4())
        now = utc_now()

        async with self._db.transaction() as tx:
            consumed = await self._verify_and_consume_otp(
                challenge_id=challenge_id,
                purpose=OtpPurpose.REGISTRATION_PHONE,
                code=code,
                session=tx,
            )
            if consumed.get("pending_registration_id") != reg_id:
                raise AuthError(
                    422, "Verification code does not match this registration."
                )

            user_doc = {
                "_id": user_id,
                "email": str(doc["email"]),
                "email_hash": str(doc["email_hash"]),
                "email_verified": True,
                "phone_number": str(doc["phone_number"]),
                "phone_hash": str(doc["phone_hash"]),
                "phone_verified": True,
                "first_name": str(doc["first_name"]),
                "last_name": str(doc["last_name"]),
                "full_name": f"{doc['first_name']} {doc['last_name']}".strip(),
                "country_code": str(doc["country_code"]),
                "company_website": str(doc["company_website"]),
                "marketing_consent": bool(doc["marketing_consent"]),
                "terms_accepted_at": ensure_utc(doc["terms_accepted_at"]),
                "terms_version": str(doc["terms_version"]),
                "status": "active",
                "created_at": now,
                "updated_at": now,
            }
            try:
                await self._repo.insert_user(user_doc, session=tx)
            except DuplicateKeyError as exc:
                raise AuthError(
                    409,
                    "An account with this email or mobile number already exists. "
                    "Log in instead.",
                ) from exc

            await self._repo.delete_pending_registration(reg_id, session=tx)
            tokens = await self._create_session_tokens(
                user_id=user_id, ctx=ctx, session=tx
            )
            await self._repo.record_audit(
                event_type="registration_completed",
                outcome="success",
                user_id=user_id,
                device_label=summarize_device(ctx.user_agent),
                ip_hash=self._ip_hash(ctx.ip_address),
                session=tx,
            )
        return tokens

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------

    async def request_login_otp(
        self, payload: LoginOtpRequest, ctx: RequestContext
    ) -> OtpChallengeResponse:
        if payload.channel == OtpChannel.EMAIL:
            if not payload.email:
                raise AuthError(422, "Enter your email address.")
            try:
                normalized = normalize_email(payload.email)
            except ValueError as exc:
                raise AuthError(422, str(exc)) from exc
            identity_hash = self._identity_hash(normalized)
            await self._enforce_rate_limit(
                ip=ctx.ip_address, identity_hash=identity_hash
            )
            user = await self._repo.find_user_by_email_hash(identity_hash)
            purpose = OtpPurpose.LOGIN_EMAIL
        else:
            if not payload.phone_number:
                raise AuthError(422, "Enter your mobile number.")
            try:
                normalized = normalize_phone_number(
                    payload.phone_number, payload.country_code
                )
            except ValueError as exc:
                raise AuthError(422, str(exc)) from exc
            identity_hash = self._identity_hash(normalized)
            await self._enforce_rate_limit(
                ip=ctx.ip_address, identity_hash=identity_hash
            )
            user = await self._repo.find_user_by_phone_hash(identity_hash)
            purpose = OtpPurpose.LOGIN_PHONE

        ttl = self._settings.auth_otp_ttl_seconds
        cooldown = self._settings.auth_otp_resend_cooldown_seconds
        if user is None or user.get("status") != "active":
            # Enumeration-resistant: identical shape without sending OTP.
            return OtpChallengeResponse(
                challenge_id=str(uuid4()),
                channel=payload.channel,
                expires_in=ttl,
                resend_available_in=cooldown,
            )

        challenge_id, ttl, cooldown = await self._issue_otp_challenge(
            purpose=purpose,
            channel=payload.channel,
            recipient=normalized,
            identity_hash=identity_hash,
            ctx=ctx,
            user_id=str(user["_id"]),
        )
        return OtpChallengeResponse(
            challenge_id=challenge_id,
            channel=payload.channel,
            expires_in=ttl,
            resend_available_in=cooldown,
        )

    async def verify_login_otp(
        self,
        *,
        challenge_id: str,
        code: str,
        ctx: RequestContext,
    ) -> SessionTokens:
        ch = await self._repo.find_otp_challenge(challenge_id)
        if ch is None or ch["purpose"] not in (
            OtpPurpose.LOGIN_EMAIL.value,
            OtpPurpose.LOGIN_PHONE.value,
        ):
            raise AuthError(422, "Invalid or expired verification code.")

        purpose = OtpPurpose(str(ch["purpose"]))
        try:
            consumed = await self._verify_and_consume_otp(
                challenge_id=challenge_id,
                purpose=purpose,
                code=code,
            )
        except AuthError:
            if ch.get("user_id"):
                await self._repo.record_audit(
                    event_type="login_failure",
                    outcome="failure",
                    user_id=str(ch["user_id"]),
                    channel=str(ch["channel"]),
                    device_label=summarize_device(ctx.user_agent),
                    ip_hash=self._ip_hash(ctx.ip_address),
                )
            raise

        user_id = str(consumed["user_id"])
        user = await self._repo.find_user_by_id(user_id)
        if user is None or user.get("status") != "active":
            raise AuthError(403, "Account is not active.")

        tokens = await self._create_session_tokens(user_id=user_id, ctx=ctx)
        await self._repo.record_audit(
            event_type="login_success",
            outcome="success",
            user_id=user_id,
            channel=str(consumed["channel"]),
            device_label=summarize_device(ctx.user_agent),
            ip_hash=self._ip_hash(ctx.ip_address),
        )
        return tokens

    # ------------------------------------------------------------------
    # Sessions, Refresh, Logout
    # ------------------------------------------------------------------

    async def refresh_session(
        self,
        *,
        refresh_token: str | None,
        csrf_cookie: str | None,
        csrf_header: str | None,
    ) -> SessionTokens:
        if not refresh_token:
            raise AuthError(401, "Session not found. Please sign in.")
        expected_csrf = csrf_token_for_refresh(self._jwt_secret, refresh_token)
        if (
            not csrf_cookie
            or not csrf_header
            or not hmac.compare_digest(csrf_cookie, csrf_header)
            or not hmac.compare_digest(csrf_header, expected_csrf)
        ):
            raise AuthError(403, "Invalid CSRF token.")

        old_hash = self._token_hash(refresh_token)
        new_refresh = generate_opaque_token()
        new_hash = self._token_hash(new_refresh)
        new_expires = utc_now() + timedelta(days=self._settings.auth_refresh_token_days)

        rotated = await self._repo.rotate_session_refresh(
            old_refresh_hash=old_hash,
            new_refresh_hash=new_hash,
            new_expires_at=new_expires,
        )
        if rotated is None:
            raise AuthError(401, "Session expired or revoked. Please sign in again.")

        user_id = str(rotated["user_id"])
        user = await self._repo.find_user_by_id(user_id)
        if user is None or user.get("status") != "active":
            raise AuthError(401, "Account is not active.")

        access_token, expires_in = issue_access_token(
            self._settings, user_id=user_id, session_id=str(rotated["_id"])
        )
        new_csrf = csrf_token_for_refresh(self._jwt_secret, new_refresh)
        return SessionTokens(
            response=AuthTokenResponse(
                access_token=access_token,
                expires_in=expires_in,
                csrf_token=new_csrf,
            ),
            refresh_token=new_refresh,
            csrf_token=new_csrf,
        )

    async def logout(
        self,
        *,
        user_id: str,
        session_id: str,
        ctx: RequestContext,
    ) -> None:
        await self._repo.revoke_session(
            session_id=session_id, user_id=user_id, reason="logout"
        )
        await self._repo.record_audit(
            event_type="logout",
            outcome="success",
            user_id=user_id,
            session_id=session_id,
            device_label=summarize_device(ctx.user_agent),
            ip_hash=self._ip_hash(ctx.ip_address),
        )

    async def logout_all(
        self,
        *,
        user_id: str,
        user_email: str,
        ctx: RequestContext,
    ) -> int:
        count = await self._repo.revoke_all_sessions(
            user_id=user_id, reason="logout_all"
        )
        await self._repo.record_audit(
            event_type="logout_all",
            outcome="success",
            user_id=user_id,
            device_label=summarize_device(ctx.user_agent),
            ip_hash=self._ip_hash(ctx.ip_address),
        )
        await self._comm.enqueue_security_notice(
            recipient=user_email,
            event="logout_all",
            idempotency_key=f"logout_all:{user_id}:{uuid4().hex}",
        )
        return count

    # ------------------------------------------------------------------
    # Profile, Sessions, Login History
    # ------------------------------------------------------------------

    def build_profile(
        self, user: dict[str, Any], session_doc: dict[str, Any]
    ) -> UserProfileResponse:
        reauth_at = session_doc.get("last_reauth_at")
        valid_until: datetime | None = None
        if reauth_at is not None:
            valid_until = ensure_utc(reauth_at) + timedelta(
                minutes=self._settings.auth_step_up_max_age_minutes
            )
        return UserProfileResponse(
            id=str(user["_id"]),
            email=str(user["email"]),
            first_name=str(user["first_name"]),
            last_name=str(user["last_name"]),
            full_name=str(user["full_name"]),
            phone_number=str(user["phone_number"]),
            country_code=str(user["country_code"]),
            company_website=str(user["company_website"]),
            marketing_consent=bool(user["marketing_consent"]),
            email_verified=bool(user["email_verified"]),
            phone_verified=bool(user["phone_verified"]),
            status=str(user["status"]),
            created_at=ensure_utc(user["created_at"]),
            recent_auth_valid_until=valid_until,
        )

    async def update_profile(
        self,
        *,
        user_id: str,
        session_doc: dict[str, Any],
        payload: UpdateProfileRequest,
        ctx: RequestContext,
    ) -> UserProfileResponse:
        updated = await self._repo.update_user_profile(
            user_id,
            first_name=payload.first_name,
            last_name=payload.last_name,
            country_code=payload.country_code,
            company_website=payload.company_website,
            marketing_consent=payload.marketing_consent,
        )
        if updated is None:
            raise AuthError(404, "User not found.")
        await self._repo.record_audit(
            event_type="profile_updated",
            outcome="success",
            user_id=user_id,
            session_id=str(session_doc["_id"]),
            device_label=summarize_device(ctx.user_agent),
            ip_hash=self._ip_hash(ctx.ip_address),
        )
        return self.build_profile(updated, session_doc)

    async def list_sessions(
        self, *, user_id: str, current_session_id: str
    ) -> list[SessionItem]:
        docs = await self._repo.list_active_sessions(user_id)
        return [
            SessionItem(
                id=str(d["_id"]),
                device_label=str(d["device_label"]),
                created_at=ensure_utc(d["created_at"]),
                last_seen_at=ensure_utc(d["last_seen_at"]),
                expires_at=ensure_utc(d["expires_at"]),
                is_current=str(d["_id"]) == current_session_id,
            )
            for d in docs
        ]

    async def revoke_session(
        self,
        *,
        user_id: str,
        user_email: str,
        target_session_id: str,
        ctx: RequestContext,
    ) -> None:
        revoked = await self._repo.revoke_session(
            session_id=target_session_id,
            user_id=user_id,
            reason="user_revoked",
        )
        if not revoked:
            raise AuthError(404, "Active session not found.")
        await self._repo.record_audit(
            event_type="session_revoked",
            outcome="success",
            user_id=user_id,
            session_id=target_session_id,
            device_label=summarize_device(ctx.user_agent),
            ip_hash=self._ip_hash(ctx.ip_address),
        )
        await self._comm.enqueue_security_notice(
            recipient=user_email,
            event="session_revoked",
            idempotency_key=f"revoke:{target_session_id}",
        )

    async def list_login_history(self, user_id: str) -> list[LoginHistoryItem]:
        docs = await self._repo.list_login_history(user_id)
        return [
            LoginHistoryItem(
                id=str(d["_id"]),
                event_type=str(d["event_type"]),
                outcome=str(d["outcome"]),
                channel=d.get("channel"),
                device_label=d.get("device_label"),
                detail=d.get("detail"),
                created_at=ensure_utc(d["created_at"]),
            )
            for d in docs
        ]

    # ------------------------------------------------------------------
    # Step-Up Reauthentication & Secure Contact Changes
    # ------------------------------------------------------------------

    async def request_step_up_otp(
        self,
        *,
        user: dict[str, Any],
        channel: OtpChannel,
        ctx: RequestContext,
    ) -> OtpChallengeResponse:
        if channel == OtpChannel.EMAIL:
            recipient = str(user["email"])
            identity_hash = str(user["email_hash"])
            purpose = OtpPurpose.STEP_UP_EMAIL
        else:
            recipient = str(user["phone_number"])
            identity_hash = str(user["phone_hash"])
            purpose = OtpPurpose.STEP_UP_PHONE

        await self._enforce_rate_limit(ip=ctx.ip_address, identity_hash=identity_hash)
        challenge_id, ttl, cooldown = await self._issue_otp_challenge(
            purpose=purpose,
            channel=channel,
            recipient=recipient,
            identity_hash=identity_hash,
            ctx=ctx,
            user_id=str(user["_id"]),
        )
        return OtpChallengeResponse(
            challenge_id=challenge_id,
            channel=channel,
            expires_in=ttl,
            resend_available_in=cooldown,
        )

    async def verify_step_up_otp(
        self,
        *,
        user_id: str,
        session_id: str,
        challenge_id: str,
        code: str,
        ctx: RequestContext,
    ) -> datetime:
        ch = await self._repo.find_otp_challenge(challenge_id)
        if (
            ch is None
            or ch.get("user_id") != user_id
            or ch["purpose"]
            not in (
                OtpPurpose.STEP_UP_EMAIL.value,
                OtpPurpose.STEP_UP_PHONE.value,
            )
        ):
            raise AuthError(422, "Invalid or expired verification code.")
        await self._verify_and_consume_otp(
            challenge_id=challenge_id,
            purpose=OtpPurpose(str(ch["purpose"])),
            code=code,
        )
        await self._repo.update_session_reauth(session_id)
        await self._repo.record_audit(
            event_type="step_up_verified",
            outcome="success",
            user_id=user_id,
            session_id=session_id,
            channel=str(ch["channel"]),
            device_label=summarize_device(ctx.user_agent),
            ip_hash=self._ip_hash(ctx.ip_address),
        )
        return utc_now() + timedelta(
            minutes=self._settings.auth_step_up_max_age_minutes
        )

    async def request_contact_change(
        self,
        *,
        user: dict[str, Any],
        payload: ContactChangeRequest,
        ctx: RequestContext,
    ) -> ContactChangeChallengeResponse:
        user_id = str(user["_id"])
        if payload.channel == OtpChannel.EMAIL:
            if not payload.new_email:
                raise AuthError(422, "Enter the new email address.")
            try:
                new_value = normalize_email(payload.new_email)
            except ValueError as exc:
                raise AuthError(422, str(exc)) from exc
            new_hash = self._identity_hash(new_value)
            if new_hash == user["email_hash"]:
                raise AuthError(
                    422, "New email must be different from your current email."
                )
            await self._enforce_rate_limit(ip=ctx.ip_address, identity_hash=new_hash)
            if await self._repo.find_user_by_email_hash(new_hash) is not None:
                raise AuthError(409, "This email already belongs to another account.")
            purpose = OtpPurpose.CONTACT_CHANGE_EMAIL
        else:
            if not payload.new_phone_number:
                raise AuthError(422, "Enter the new mobile number.")
            try:
                new_value = normalize_phone_number(
                    payload.new_phone_number,
                    payload.country_code or str(user["country_code"]),
                )
            except ValueError as exc:
                raise AuthError(422, str(exc)) from exc
            new_hash = self._identity_hash(new_value)
            if new_hash == user["phone_hash"]:
                raise AuthError(
                    422, "New mobile number must be different from your current number."
                )
            await self._enforce_rate_limit(ip=ctx.ip_address, identity_hash=new_hash)
            if await self._repo.find_user_by_phone_hash(new_hash) is not None:
                raise AuthError(
                    409, "This mobile number already belongs to another account."
                )
            purpose = OtpPurpose.CONTACT_CHANGE_PHONE

        now = utc_now()
        request_id = str(uuid4())
        challenge_id, ttl, cooldown = await self._issue_otp_challenge(
            purpose=purpose,
            channel=payload.channel,
            recipient=new_value,
            identity_hash=new_hash,
            ctx=ctx,
            user_id=user_id,
            contact_change_id=request_id,
        )
        await self._repo.create_contact_change(
            {
                "_id": request_id,
                "user_id": user_id,
                "channel": payload.channel.value,
                "new_value_encrypted": self._crypto.encrypt_json({"value": new_value}),
                "new_value_hash": new_hash,
                "challenge_id": challenge_id,
                "completed_at": None,
                "cancelled_at": None,
                "created_at": now,
                "expires_at": now + timedelta(seconds=ttl),
            }
        )
        return ContactChangeChallengeResponse(
            request_id=request_id,
            challenge_id=challenge_id,
            channel=payload.channel,
            expires_in=ttl,
            resend_available_in=cooldown,
        )

    async def verify_contact_change(
        self,
        *,
        user: dict[str, Any],
        current_session_id: str,
        payload: ContactChangeVerifyRequest,
        ctx: RequestContext,
    ) -> UserProfileResponse:
        user_id = str(user["_id"])
        req_doc = await self._repo.find_contact_change(payload.request_id, user_id)
        if req_doc is None or req_doc.get("challenge_id") != payload.challenge_id:
            raise AuthError(404, "Contact change request not found.")
        if (
            req_doc.get("completed_at") is not None
            or req_doc.get("cancelled_at") is not None
        ):
            raise AuthError(422, "This contact change request is no longer active.")

        channel = OtpChannel(str(req_doc["channel"]))
        purpose = (
            OtpPurpose.CONTACT_CHANGE_EMAIL
            if channel == OtpChannel.EMAIL
            else OtpPurpose.CONTACT_CHANGE_PHONE
        )
        new_value = str(
            self._crypto.decrypt_json(str(req_doc["new_value_encrypted"]))["value"]
        )
        new_hash = str(req_doc["new_value_hash"])
        old_email = str(user["email"])

        async with self._db.transaction() as tx:
            await self._verify_and_consume_otp(
                challenge_id=payload.challenge_id,
                purpose=purpose,
                code=payload.code,
                session=tx,
            )
            completed = await self._repo.complete_contact_change(
                request_id=payload.request_id,
                user_id=user_id,
                session=tx,
            )
            if completed is None:
                raise AuthError(
                    422, "Contact change request has expired or already completed."
                )
            try:
                updated_user = await self._repo.update_user_contact(
                    user_id,
                    channel=channel.value,
                    value=new_value,
                    value_hash=new_hash,
                    session=tx,
                )
            except DuplicateKeyError as exc:
                raise AuthError(
                    409, "This contact already belongs to another account."
                ) from exc
            if updated_user is None:
                raise AuthError(404, "User not found.")

            await self._repo.revoke_all_sessions(
                user_id=user_id,
                reason="contact_changed",
                exclude_session_id=current_session_id,
                session=tx,
            )
            event_type = (
                "email_changed" if channel == OtpChannel.EMAIL else "mobile_changed"
            )
            await self._repo.record_audit(
                event_type=event_type,
                outcome="success",
                user_id=user_id,
                session_id=current_session_id,
                channel=channel.value,
                device_label=summarize_device(ctx.user_agent),
                ip_hash=self._ip_hash(ctx.ip_address),
                session=tx,
            )
            if channel == OtpChannel.EMAIL:
                await self._comm.enqueue_security_notice(
                    recipient=old_email,
                    event="email_changed_old",
                    idempotency_key=f"cc_old:{payload.request_id}",
                    session=tx,
                )
                await self._comm.enqueue_security_notice(
                    recipient=new_value,
                    event="email_changed_new",
                    idempotency_key=f"cc_new:{payload.request_id}",
                    session=tx,
                )
            else:
                await self._comm.enqueue_security_notice(
                    recipient=old_email,
                    event="mobile_changed",
                    idempotency_key=f"cc_mob:{payload.request_id}",
                    session=tx,
                )

        session_doc = await self._repo.find_session_by_id(current_session_id)
        assert session_doc is not None
        return self.build_profile(updated_user, session_doc)

    async def cancel_contact_change(self, *, user_id: str, request_id: str) -> None:
        cancelled = await self._repo.cancel_contact_change(
            request_id=request_id, user_id=user_id
        )
        if not cancelled:
            raise AuthError(404, "Active contact change request not found.")
        await self._repo.invalidate_challenges_for_contact_change(
            contact_change_id=request_id
        )
