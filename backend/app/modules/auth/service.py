import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from hmac import compare_digest
from typing import Literal, cast

import jwt
from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import OperationFailure

from app.core.config import Settings
from app.db.base import MongoObjectId, utc_now
from app.db.repository import Database
from app.integrations.otp.providers import (
    EmailOtpProvider,
    SmsOtpProvider,
)
from app.modules.auth.audit_models import (
    AuthAuditEventDocument,
    AuthAuditEventType,
)
from app.modules.auth.audit_repository import AuthAuditRepository
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.auth.delivery_outbox import AuthOtpDeliveryOutboxRepository
from app.modules.auth.models import (
    AuthSessionDocument,
    ContactChangePurpose,
    ContactChangeStage,
    OtpChannel,
    OtpPurpose,
)
from app.modules.auth.otp_repository import (
    ActiveOtpChallengeRepository,
    AuthSessionRepository,
)
from app.modules.auth.privacy import hmac_sha256
from app.modules.auth.rate_limit_repository import AuthRateLimitRepository
from app.modules.auth.schemas import (
    LoginEmailOtpRequest,
    LoginPhoneOtpRequest,
    RegistrationEmailChangeRequest,
    RegistrationEmailOtpRequest,
    RegistrationPhoneChangeRequest,
    RegistrationPhoneOtpRequest,
)
from app.modules.notifications.email_templates import (
    account_notice_email,
    contact_change_email,
    encode_email_payload,
)
from app.modules.notifications.models import (
    SESSION_PREFIX,
    NotificationChannel,
    notification_binding,
)
from app.modules.notifications.repository import NotificationRepository
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from app.modules.users.repository import InvalidStoredIdentity, UserRepository

OTP_LENGTH = 6
JWT_ALGORITHM = "HS256"


@dataclass(frozen=True, slots=True)
class AuthPrincipal:
    user: UserDocument
    session: AuthSessionDocument
    scope: Literal["full", "registration"] = "full"


@dataclass(frozen=True, slots=True)
class IssuedTokens:
    access_token: str
    refresh_token: str
    csrf_token: str
    expires_in: int
    onboarding_status: str
    session: AuthSessionDocument


class AuthService:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        email_provider: EmailOtpProvider | None,
        sms_provider: SmsOtpProvider | None,
        logger: logging.Logger,
    ) -> None:
        self._settings = settings
        self._database = database
        if settings.auth_delivery_encryption_key is None:
            raise ValueError("Authentication delivery encryption key is required")
        self._delivery_cipher = OtpDeliveryCipher(settings.auth_delivery_encryption_key)
        self._email_provider = email_provider
        self._sms_provider = sms_provider
        self._logger = logger
        self._users = UserRepository(database)
        self._active_challenges = ActiveOtpChallengeRepository(database)
        self._outbox = AuthOtpDeliveryOutboxRepository(database)
        self._sessions = AuthSessionRepository(database)
        self._limits = AuthRateLimitRepository(database)
        self._audit = AuthAuditRepository(database)
        self._contact_changes = ContactChangeRepository(database)
        self._notifications = NotificationRepository(database)

    def _secret(
        self,
        setting: Literal["auth_jwt_secret", "auth_otp_secret"],
    ) -> str:
        value = (
            self._settings.auth_jwt_secret
            if setting == "auth_jwt_secret"
            else self._settings.auth_otp_secret
        )
        if value is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication is unavailable",
            )
        return value.get_secret_value()

    def _otp_digest(self, challenge_id: str, user_id: MongoObjectId, code: str) -> str:
        return hmac_sha256(
            self._secret("auth_otp_secret"),
            "auth_otp",
            f"{challenge_id}:{user_id}:{code}",
        )

    def _identity_digest(self, identity: str) -> str:
        return hmac_sha256(
            self._secret("auth_otp_secret"),
            "auth_identity",
            identity,
        )

    def _user_identity_digest(self, user: UserDocument) -> str:
        return hmac_sha256(
            self._secret("auth_otp_secret"),
            "session_identity",
            f"{user.normalized_email}\0{user.phone_number or ''}",
        )

    async def _should_audit_rate_limit(
        self,
        *,
        scope: str,
        identifier_hash: str,
        window_seconds: int,
    ) -> bool:
        counter, _ = await self._limits.increment(
            scope=f"audit_rl:{scope}"[:64],
            identifier_hash=identifier_hash,
            window_seconds=window_seconds,
        )
        return counter.count <= self._settings.auth_audit_rate_limit_max_per_window

    async def _check_rate_limits(
        self,
        *,
        scope: str,
        identity: str,
        client_ip: str,
        request_id: str,
        identity_limit: int | None = None,
    ) -> None:
        window = self._settings.auth_rate_limit_window_seconds
        identity_hash = self._identity_digest(identity)
        ip_hash = self._ip_digest(client_ip)
        identity_counter, _ = await self._limits.increment(
            scope=f"{scope}:identity",
            identifier_hash=identity_hash,
            window_seconds=window,
        )
        ip_counter, _ = await self._limits.increment(
            scope=f"{scope}:ip",
            identifier_hash=ip_hash,
            window_seconds=window,
        )
        identity_exceeded = identity_counter.count > (
            identity_limit
            if identity_limit is not None
            else self._settings.auth_rate_limit_identity_max
        )
        ip_exceeded = ip_counter.count > self._settings.auth_rate_limit_ip_max
        if identity_exceeded or ip_exceeded:
            if await self._should_audit_rate_limit(
                scope=scope,
                identifier_hash=ip_hash if ip_exceeded else identity_hash,
                window_seconds=window,
            ):
                await self._audit_event(
                    event_type=AuthAuditEventType.RATE_LIMIT_EXCEEDED,
                    request_id=request_id,
                    identity=identity,
                    client_ip=client_ip,
                    outcome="failure",
                    reason_code="request_rate_limit",
                )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests",
            )

    async def _check_cooldown(
        self,
        purpose: OtpPurpose,
        identity: str,
        *,
        client_ip: str,
        request_id: str,
    ) -> None:
        cooldown_scope = f"otp_cooldown:{purpose.value}"
        identity_hash = self._identity_digest(identity)
        counter, _ = await self._limits.increment(
            scope=cooldown_scope,
            identifier_hash=identity_hash,
            window_seconds=self._settings.auth_otp_resend_cooldown_seconds,
        )
        if counter.count > 1:
            if await self._should_audit_rate_limit(
                scope=cooldown_scope,
                identifier_hash=identity_hash,
                window_seconds=self._settings.auth_otp_resend_cooldown_seconds,
            ):
                await self._audit_event(
                    event_type=AuthAuditEventType.RATE_LIMIT_EXCEEDED,
                    request_id=request_id,
                    identity=identity,
                    client_ip=client_ip,
                    outcome="failure",
                    reason_code="otp_resend_cooldown",
                )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests",
            )

    def _require_provider(self, channel: OtpChannel) -> None:
        # Live providers enqueue here; their credentials stay in their workers.
        if (
            channel is OtpChannel.EMAIL
            and self._settings.auth_email_provider == "resend"
        ):
            return
        if channel is OtpChannel.PHONE and self._settings.auth_sms_provider in (
            "2factor_live",
            "2factor_custom_live",
        ):
            return
        provider = (
            self._email_provider if channel is OtpChannel.EMAIL else self._sms_provider
        )
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication is unavailable",
            )

    async def _audit_event(
        self,
        *,
        event_type: AuthAuditEventType,
        request_id: str,
        identity: str,
        client_ip: str,
        outcome: str = "accepted",
        reason_code: str | None = None,
        user_id: MongoObjectId | None = None,
        channel: str | None = None,
        user_agent: str | None = None,
        session: AsyncClientSession | None = None,
    ) -> None:
        from app.modules.auth.device_info import summarize_user_agent

        device = summarize_user_agent(user_agent)
        if session is None:
            await self._audit.append(
                event_type=event_type,
                outcome=outcome,
                request_id=request_id,
                normalized_email_hash=self._identity_digest(identity),
                ip_hash=hmac_sha256(
                    self._secret("auth_otp_secret"),
                    "auth_ip",
                    client_ip or "unknown",
                ),
                actor_user_id=user_id,
                reason_code=reason_code,
                channel=channel,
                device_type=device["device_type"],
                browser_name=device["browser_name"],
                browser_version=device["browser_version"],
                os_name=device["os_name"],
                os_version=device["os_version"],
            )
        else:
            await self._audit.append(
                event_type=event_type,
                outcome=outcome,
                request_id=request_id,
                normalized_email_hash=self._identity_digest(identity),
                ip_hash=hmac_sha256(
                    self._secret("auth_otp_secret"),
                    "auth_ip",
                    client_ip or "unknown",
                ),
                actor_user_id=user_id,
                reason_code=reason_code,
                channel=channel,
                device_type=device["device_type"],
                browser_name=device["browser_name"],
                browser_version=device["browser_version"],
                os_name=device["os_name"],
                os_version=device["os_version"],
                session=session,
            )

    async def _send_challenge(
        self,
        *,
        user: UserDocument,
        channel: OtpChannel,
        purpose: OtpPurpose,
        identity: str,
        request_id: str,
        client_ip: str,
    ) -> str:
        challenge_id = secrets.token_urlsafe(24)
        code = f"{secrets.randbelow(10**OTP_LENGTH):0{OTP_LENGTH}d}"
        digest = self._otp_digest(challenge_id, user.id, code)
        expires_at = utc_now() + timedelta(seconds=self._settings.auth_otp_ttl_seconds)
        identity_digest = self._identity_digest(identity)
        slot = await self._active_challenges.supersede(
            identity_digest=identity_digest,
            channel=channel,
            purpose=purpose,
            challenge_id=challenge_id,
            user_id=user.id,
            otp_digest=digest,
            expires_at=expires_at,
        )
        await self._outbox.cancel_pending(
            identity_digest=identity_digest,
            channel=channel,
            purpose=purpose,
            before_generation=slot.generation,
        )
        await self._outbox.create_delivery(
            challenge_id=challenge_id,
            generation=slot.generation,
            user_id=user.id,
            channel=channel,
            purpose=purpose,
            identity_digest=identity_digest,
            otp_digest=digest,
            encrypted_code=self._delivery_cipher.encrypt(
                kind="otp",
                challenge_id=challenge_id,
                channel=channel.value,
                purpose=purpose.value,
                value=code,
            ),
            request_id=request_id,
            ip_hash=self._ip_digest(client_ip),
            expires_at=expires_at,
        )
        await self._audit_event(
            event_type=(
                AuthAuditEventType.VERIFICATION_RESENT
                if slot.generation > 1
                else AuthAuditEventType.VERIFICATION_REQUESTED
            ),
            request_id=request_id,
            identity=identity,
            client_ip=client_ip,
            user_id=user.id,
        )
        return challenge_id

    async def check_registration_email(
        self,
        email: str,
    ) -> bool:
        existing = await self._users.get_by_email(email.strip().casefold())
        if not isinstance(existing, UserDocument):
            return True
        return existing.status is UserStatus.PENDING and existing.deleted_at is None

    async def request_registration_email(
        self,
        data: RegistrationEmailOtpRequest,
        *,
        client_ip: str,
        request_id: str,
    ) -> str:
        email = data.email.strip().casefold()
        await self._check_rate_limits(
            scope="registration_request",
            identity=email,
            client_ip=client_ip,
            request_id=request_id,
        )
        self._require_provider(OtpChannel.EMAIL)
        await self._check_cooldown(
            OtpPurpose.REGISTRATION_EMAIL,
            email,
            client_ip=client_ip,
            request_id=request_id,
        )
        identity_digest = self._identity_digest(email)
        challenge_id = secrets.token_urlsafe(24)
        expires_at = utc_now() + timedelta(seconds=self._settings.auth_otp_ttl_seconds)
        slot = await self._active_challenges.supersede(
            identity_digest=identity_digest,
            channel=OtpChannel.EMAIL,
            purpose=OtpPurpose.REGISTRATION_EMAIL,
            challenge_id=challenge_id,
            user_id=None,
            otp_digest=None,
            expires_at=expires_at,
        )
        await self._outbox.cancel_pending(
            identity_digest=identity_digest,
            channel=OtpChannel.EMAIL,
            purpose=OtpPurpose.REGISTRATION_EMAIL,
            before_generation=slot.generation,
        )
        await self._outbox.create_registration_request(
            challenge_id=challenge_id,
            generation=slot.generation,
            identity_digest=identity_digest,
            encrypted_identity=self._delivery_cipher.encrypt(
                kind="identity",
                challenge_id=challenge_id,
                channel=OtpChannel.EMAIL.value,
                purpose=OtpPurpose.REGISTRATION_EMAIL.value,
                value=email,
            ),
            encrypted_registration=self._delivery_cipher.encrypt(
                kind="registration",
                challenge_id=challenge_id,
                channel=OtpChannel.EMAIL.value,
                purpose=OtpPurpose.REGISTRATION_EMAIL.value,
                value=data.model_dump_json(),
            ),
            request_id=request_id,
            ip_hash=self._ip_digest(client_ip),
            expires_at=expires_at,
        )
        await self._audit_event(
            event_type=AuthAuditEventType.REGISTRATION_REQUESTED,
            request_id=request_id,
            identity=email,
            client_ip=client_ip,
        )
        await self._audit_event(
            event_type=AuthAuditEventType.VERIFICATION_REQUESTED,
            request_id=request_id,
            identity=email,
            client_ip=client_ip,
        )
        return challenge_id

    async def request_registration_phone(
        self,
        principal: AuthPrincipal,
        data: RegistrationPhoneOtpRequest | None = None,
        *,
        client_ip: str,
        request_id: str,
    ) -> str:
        user = principal.user
        if (
            user.onboarding_status is not OnboardingStatus.PENDING_PHONE_VERIFICATION
            or user.phone_verified_at is not None
        ):
            raise HTTPException(status_code=400, detail="Invalid request")
        phone_identity: str | None
        if data is not None:
            phone_identity = data.phone_number
            conflict = await self._users.get_by_phone(phone_identity)
            if conflict is not None and conflict.id != user.id:
                raise HTTPException(
                    status_code=409,
                    detail="A registration or account already uses this mobile number",
                )
            updated = await self._users.replace_pending_phone(
                user.id,
                new_phone=phone_identity,
            )
            if updated is None:
                raise HTTPException(status_code=400, detail="Invalid request")
        else:
            phone_identity = user.phone_number
        if phone_identity is None:
            raise HTTPException(status_code=400, detail="Invalid request")
        phone_number = str(phone_identity)
        await self._check_rate_limits(
            scope="registration_phone_request",
            identity=phone_number,
            client_ip=client_ip,
            request_id=request_id,
        )
        self._require_provider(OtpChannel.PHONE)
        await self._check_cooldown(
            OtpPurpose.REGISTRATION_PHONE,
            phone_number,
            client_ip=client_ip,
            request_id=request_id,
        )
        return await self._send_challenge(
            user=user,
            channel=OtpChannel.PHONE,
            purpose=OtpPurpose.REGISTRATION_PHONE,
            identity=phone_number,
            request_id=request_id,
            client_ip=client_ip,
        )

    async def change_registration_email(
        self,
        data: RegistrationEmailChangeRequest,
        *,
        client_ip: str,
        request_id: str,
    ) -> str:
        challenge = await self._active_challenges.get_by_challenge_id(data.challenge_id)
        if (
            challenge is None
            or challenge.purpose is not OtpPurpose.REGISTRATION_EMAIL
            or challenge.consumed_at is not None
            or challenge.invalidated_at is not None
            or challenge.expires_at <= utc_now()
        ):
            raise HTTPException(status_code=400, detail="Invalid or expired challenge")
        old_email = ""
        if challenge.user_id is not None:
            user = await self._users.get(challenge.user_id)
            if user is None:
                raise HTTPException(status_code=400, detail="Invalid challenge")
            old_email = user.normalized_email
        else:
            outbox = await self._outbox.get_by_challenge(data.challenge_id)
            if outbox is None or outbox.encrypted_identity is None:
                raise HTTPException(status_code=400, detail="Invalid challenge")
            try:
                old_email = (
                    self._delivery_cipher.decrypt(
                        outbox.encrypted_identity,
                        kind="identity",
                        challenge_id=data.challenge_id,
                        channel=OtpChannel.EMAIL.value,
                        purpose=OtpPurpose.REGISTRATION_EMAIL.value,
                    )
                    .strip()
                    .casefold()
                )
            except Exception:
                raise HTTPException(
                    status_code=400, detail="Invalid challenge"
                ) from None
        if not old_email:
            raise HTTPException(status_code=400, detail="Invalid challenge")
        existing = await self._users.get_by_email(data.email)
        if existing is not None and existing.normalized_email != old_email:
            raise HTTPException(
                status_code=409,
                detail="An account or pending registration uses this email",
            )
        await self._check_rate_limits(
            scope="registration_request",
            identity=data.email.strip().casefold(),
            client_ip=client_ip,
            request_id=request_id,
        )
        await self._check_cooldown(
            OtpPurpose.REGISTRATION_EMAIL,
            data.email.strip().casefold(),
            client_ip=client_ip,
            request_id=request_id,
        )
        old_identity_digest = challenge.identity_digest
        await self._outbox.cancel_pending(
            identity_digest=old_identity_digest,
            channel=OtpChannel.EMAIL,
            purpose=OtpPurpose.REGISTRATION_EMAIL,
            before_generation=challenge.generation + 1,
        )
        await self._active_challenges.invalidate(
            data.challenge_id,
            generation=challenge.generation,
        )
        user = await self._users.get_by_email(old_email)
        if user is None:
            raise HTTPException(status_code=400, detail="Invalid challenge")
        updated = await self._users.replace_pending_email(
            user.id,
            new_email=data.email.strip().casefold(),
        )
        if updated is None:
            raise HTTPException(status_code=409, detail="Email is unavailable")
        request = RegistrationEmailOtpRequest(
            email=data.email,
            first_name=updated.first_name or "Customer",
            last_name=updated.last_name or "Account",
            country_code=updated.country_code or "GB",
            company_website=updated.company_website or "https://example.org",
            marketing_consent=updated.marketing_consent,
            terms_accepted=True,
        )
        return await self.request_registration_email(
            request,
            client_ip=client_ip,
            request_id=request_id,
        )

    async def change_registration_phone(
        self,
        principal: AuthPrincipal,
        data: RegistrationPhoneChangeRequest,
        *,
        client_ip: str,
        request_id: str,
    ) -> str:
        if (
            principal.scope != "registration"
            or principal.user.onboarding_status
            is not OnboardingStatus.PENDING_PHONE_VERIFICATION
            or principal.user.phone_verified_at is not None
        ):
            raise HTTPException(status_code=401, detail="Registration not eligible")
        old_phone = principal.user.phone_number
        old_digest = self._identity_digest(old_phone) if old_phone is not None else None
        conflict = await self._users.get_by_phone(data.phone_number)
        if conflict is not None and conflict.id != principal.user.id:
            raise HTTPException(
                status_code=409,
                detail="A registration or account already uses this mobile number",
            )
        updated = await self._users.replace_pending_phone(
            principal.user.id,
            new_phone=data.phone_number,
        )
        if updated is None:
            raise HTTPException(status_code=409, detail="Mobile number is unavailable")
        await self._active_challenges.invalidate_for_user(principal.user.id)
        if old_digest is not None:
            await self._outbox.cancel_pending(
                identity_digest=old_digest,
                channel=OtpChannel.PHONE,
                purpose=OtpPurpose.REGISTRATION_PHONE,
                before_generation=1,
            )
        payload = RegistrationPhoneOtpRequest(
            channel="phone",
            country_code=data.country_code,
            phone_number=data.phone_number,
        )
        return await self.request_registration_phone(
            principal,
            payload,
            client_ip=client_ip,
            request_id=request_id,
        )

    async def get_registration_status(
        self,
        principal: AuthPrincipal,
    ) -> dict[str, object]:
        if principal.scope != "registration":
            raise HTTPException(status_code=401, detail="Registration not eligible")
        email_challenge = await self._active_challenges.get_by_user_and_purpose(
            user_id=principal.user.id,
            purpose=OtpPurpose.REGISTRATION_EMAIL,
        )
        phone_challenge = await self._active_challenges.get_by_user_and_purpose(
            user_id=principal.user.id,
            purpose=OtpPurpose.REGISTRATION_PHONE,
        )
        return {
            "onboarding_status": principal.user.onboarding_status.value,
            "email_verified": principal.user.email_verified_at is not None,
            "phone_verified": principal.user.phone_verified_at is not None,
            "email_challenge_id": (
                email_challenge.challenge_id if email_challenge is not None else None
            ),
            "phone_challenge_id": (
                phone_challenge.challenge_id if phone_challenge is not None else None
            ),
        }

    async def request_login(
        self,
        data: LoginEmailOtpRequest | LoginPhoneOtpRequest,
        *,
        client_ip: str,
        request_id: str,
    ) -> str:
        channel = OtpChannel.EMAIL if data.channel == "email" else OtpChannel.PHONE
        identity = (
            data.email.strip().casefold()
            if isinstance(data, LoginEmailOtpRequest)
            else data.phone_number
        )
        await self._check_rate_limits(
            scope="login_request",
            identity=identity,
            client_ip=client_ip,
            request_id=request_id,
        )
        self._require_provider(channel)
        purpose = (
            OtpPurpose.LOGIN_EMAIL
            if channel is OtpChannel.EMAIL
            else OtpPurpose.LOGIN_PHONE
        )
        await self._check_cooldown(
            purpose,
            identity,
            client_ip=client_ip,
            request_id=request_id,
        )
        identity_digest = self._identity_digest(identity)
        challenge_id = secrets.token_urlsafe(24)
        expires_at = utc_now() + timedelta(seconds=self._settings.auth_otp_ttl_seconds)
        slot = await self._active_challenges.supersede(
            identity_digest=identity_digest,
            channel=channel,
            purpose=purpose,
            challenge_id=challenge_id,
            user_id=None,
            otp_digest=None,
            expires_at=expires_at,
        )
        cancelled_previous = await self._outbox.cancel_pending(
            identity_digest=identity_digest,
            channel=channel,
            purpose=purpose,
            before_generation=slot.generation,
        )
        await self._outbox.create_login_request(
            challenge_id=challenge_id,
            generation=slot.generation,
            channel=channel,
            purpose=purpose,
            identity_digest=identity_digest,
            encrypted_identity=self._delivery_cipher.encrypt(
                kind="identity",
                challenge_id=challenge_id,
                channel=channel.value,
                purpose=purpose.value,
                value=identity,
            ),
            request_id=request_id,
            ip_hash=self._ip_digest(client_ip),
            expires_at=expires_at,
        )
        await self._audit_event(
            event_type=(
                AuthAuditEventType.VERIFICATION_RESENT
                if slot.generation > 1 or cancelled_previous
                else AuthAuditEventType.VERIFICATION_REQUESTED
            ),
            request_id=request_id,
            identity=identity,
            client_ip=client_ip,
        )
        await self._audit_event(
            event_type=AuthAuditEventType.LOGIN_REQUESTED,
            request_id=request_id,
            identity=identity,
            client_ip=client_ip,
        )
        return challenge_id

    def _ip_digest(self, client_ip: str) -> str:
        return hmac_sha256(
            self._secret("auth_otp_secret"),
            "auth_ip",
            client_ip or "unknown",
        )

    async def verify_otp(
        self,
        *,
        challenge_id: str,
        code: str,
        client_ip: str,
        request_id: str,
        principal: AuthPrincipal | None = None,
        allowed_purposes: frozenset[OtpPurpose] | None = None,
        user_agent: str | None = None,
    ) -> tuple[UserDocument, IssuedTokens | None, str | None]:
        challenge = await self._active_challenges.get_by_challenge_id(challenge_id)
        if challenge is None:
            # Use a fixed bucket instead of hashing caller-supplied unknown
            # challenge IDs so random IDs cannot create unbounded rate-limit rows.
            await self._check_rate_limits(
                scope="otp_verify_unknown",
                identity="unknown",
                client_ip=client_ip,
                request_id=request_id,
                identity_limit=self._settings.auth_rate_limit_ip_max,
            )
            await self._audit.append(
                event_type=AuthAuditEventType.VERIFICATION_FAILED,
                outcome="failure",
                request_id=request_id,
                ip_hash=hmac_sha256(
                    self._secret("auth_otp_secret"),
                    "auth_ip",
                    client_ip or "unknown",
                ),
                reason_code="unknown_challenge",
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        if allowed_purposes is not None and challenge.purpose not in allowed_purposes:
            raise HTTPException(status_code=400, detail="Invalid or expired code")

        identity_for_rate = challenge.identity_digest
        await self._check_rate_limits(
            scope="otp_verify",
            identity=identity_for_rate,
            client_ip=client_ip,
            request_id=request_id,
        )
        if challenge.purpose is OtpPurpose.REGISTRATION_PHONE and (
            principal is None or principal.user.id != challenge.user_id
        ):
            raise HTTPException(status_code=401, detail="Authentication required")

        if challenge.user_id is None:
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        user = await self._users.get(challenge.user_id)
        if user is None or user.deleted_at is not None:
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        if challenge.purpose in {
            OtpPurpose.REGISTRATION_EMAIL,
            OtpPurpose.REGISTRATION_PHONE,
        }:
            if user.status is not UserStatus.PENDING:
                raise HTTPException(status_code=400, detail="Invalid or expired code")
        elif user.status is not UserStatus.ACTIVE:
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        current_identifier = (
            user.normalized_email
            if challenge.channel is OtpChannel.EMAIL
            else user.phone_number or ""
        )
        if not current_identifier or not compare_digest(
            challenge.identity_digest,
            self._identity_digest(current_identifier),
        ):
            raise HTTPException(status_code=400, detail="Invalid or expired code")

        digest = self._otp_digest(challenge_id, challenge.user_id, code)
        consumed = await self._active_challenges.consume(
            challenge_id,
            generation=challenge.generation,
            otp_digest=digest,
            maximum_attempts=self._settings.auth_otp_max_attempts,
        )
        if consumed is None:
            await self._active_challenges.increment_attempt(
                challenge_id,
                generation=challenge.generation,
                maximum_attempts=self._settings.auth_otp_max_attempts,
            )
            await self._audit.append(
                event_type=AuthAuditEventType.VERIFICATION_FAILED,
                outcome="failure",
                request_id=request_id,
                normalized_email_hash=challenge.identity_digest,
                ip_hash=hmac_sha256(
                    self._secret("auth_otp_secret"),
                    "auth_ip",
                    client_ip or "unknown",
                ),
                actor_user_id=user.id,
                reason_code="invalid_or_expired_otp",
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")

        tokens: IssuedTokens | None = None
        if challenge.purpose is OtpPurpose.REGISTRATION_EMAIL:
            user = await self._users.mark_email_verified(
                user.id,
                expected_email=current_identifier,
            )
            if user is None:
                raise HTTPException(status_code=400, detail="Invalid or expired code")
            tokens = await self._create_registration_session(
                user, user_agent=user_agent
            )
        elif challenge.purpose is OtpPurpose.REGISTRATION_PHONE:
            user = await self._users.mark_phone_verified(
                user.id,
                expected_phone_number=current_identifier,
            )
            if user is None or principal is None or principal.scope != "registration":
                raise HTTPException(status_code=400, detail="Invalid or expired code")
            if (
                user.status is not UserStatus.ACTIVE
                or user.onboarding_status is not OnboardingStatus.COMPLETED
            ):
                raise HTTPException(status_code=400, detail="Invalid or expired code")
            tokens = await self._create_session(user, user_agent=user_agent)
        else:
            eligible_channel_verified = (
                user.email_verified_at is not None
                if challenge.channel is OtpChannel.EMAIL
                else user.phone_verified_at is not None
            )
            if (
                user.onboarding_status is not OnboardingStatus.COMPLETED
                or not eligible_channel_verified
            ):
                raise HTTPException(status_code=400, detail="Invalid or expired code")
            user = await self._users.record_login(
                user.id,
                expected_email=(
                    current_identifier
                    if challenge.channel is OtpChannel.EMAIL
                    else None
                ),
                expected_phone_number=(
                    current_identifier
                    if challenge.channel is OtpChannel.PHONE
                    else None
                ),
            )
            if user is None:
                raise HTTPException(status_code=400, detail="Invalid or expired code")
            tokens = await self._create_session(user, user_agent=user_agent)

        await self._audit_event(
            event_type=(
                AuthAuditEventType.LOGIN_SUCCEEDED
                if challenge.purpose in {OtpPurpose.LOGIN_EMAIL, OtpPurpose.LOGIN_PHONE}
                else AuthAuditEventType.VERIFICATION_SUCCEEDED
            ),
            request_id=request_id,
            identity=current_identifier,
            client_ip=client_ip,
            user_id=user.id,
            outcome="success",
            channel=challenge.channel.value,
            user_agent=user_agent,
        )
        return user, tokens, challenge.purpose.value

    async def list_login_history(
        self,
        user_id: MongoObjectId,
        *,
        limit: int,
        offset: int,
    ) -> list[AuthAuditEventDocument]:
        since = utc_now() - timedelta(days=self._settings.auth_login_history_days)
        return await self._audit.list_history(
            user_id,
            since=since,
            limit=limit,
            offset=offset,
        )

    def _jwt_key(self) -> str:
        return self._secret("auth_jwt_secret")

    def _create_access_token(
        self,
        user: UserDocument,
        session: AuthSessionDocument,
        *,
        scope: Literal["full", "registration"] = "full",
    ) -> str:
        now = utc_now()
        expires = now + timedelta(minutes=self._settings.auth_access_token_minutes)
        return str(
            jwt.encode(
                {
                    "sub": str(user.id),
                    "sid": str(session.id),
                    "jti": secrets.token_urlsafe(16),
                    "token_type": "access",
                    "iat": now,
                    "exp": expires,
                    "iss": self._settings.auth_jwt_issuer,
                    "aud": self._settings.auth_jwt_audience,
                    "scope": scope,
                },
                self._jwt_key(),
                algorithm=JWT_ALGORITHM,
            )
        )

    def _create_refresh_token(
        self,
        user: UserDocument,
        session_id: MongoObjectId,
        generation: int,
        expires_at: datetime,
    ) -> str:
        now = utc_now()
        return str(
            jwt.encode(
                {
                    "sub": str(user.id),
                    "sid": str(session_id),
                    "gen": generation,
                    "jti": secrets.token_urlsafe(32),
                    "token_type": "refresh",
                    "iat": now,
                    "exp": expires_at,
                    "iss": self._settings.auth_jwt_issuer,
                    "aud": self._settings.auth_jwt_audience,
                },
                self._jwt_key(),
                algorithm=JWT_ALGORITHM,
            )
        )

    def _decode_token(
        self,
        token: str,
        expected_type: Literal["access", "refresh"],
    ) -> dict[str, object]:
        try:
            claims = cast(
                dict[str, object],
                jwt.decode(
                    token,
                    self._jwt_key(),
                    algorithms=[JWT_ALGORITHM],
                    issuer=self._settings.auth_jwt_issuer,
                    audience=self._settings.auth_jwt_audience,
                    options={
                        "require": [
                            "sub",
                            "sid",
                            "jti",
                            "iat",
                            "exp",
                            "iss",
                            "aud",
                            "token_type",
                        ]
                    },
                ),
            )
        except jwt.InvalidTokenError:
            raise HTTPException(
                status_code=401, detail="Authentication required"
            ) from None
        if claims.get("token_type") != expected_type:
            raise HTTPException(status_code=401, detail="Authentication required")
        return claims

    @staticmethod
    def _object_id_claim(claims: dict[str, object], name: str) -> MongoObjectId:
        value = claims.get(name)
        if not isinstance(value, str):
            raise HTTPException(
                status_code=401,
                detail="Authentication required",
            )
        try:
            return ObjectId(value)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=401,
                detail="Authentication required",
            ) from None

    def _refresh_digest(self, token: str) -> str:
        return hmac_sha256(self._jwt_key(), "refresh_token", token)

    async def _create_session(
        self,
        user: UserDocument,
        *,
        user_agent: str | None = None,
    ) -> IssuedTokens:
        session_id = ObjectId()
        expires_at = utc_now() + timedelta(days=self._settings.auth_refresh_token_days)
        refresh_token = self._create_refresh_token(
            user,
            session_id,
            0,
            expires_at,
        )
        from app.modules.auth.device_info import summarize_user_agent

        device = summarize_user_agent(user_agent)
        session = await self._sessions.create(
            session_id=session_id,
            user_id=user.id,
            refresh_generation=0,
            refresh_token_digest=self._refresh_digest(refresh_token),
            identity_digest=self._user_identity_digest(user),
            expires_at=expires_at,
            device_type=device["device_type"] or "unknown",
            browser_name=device["browser_name"],
            browser_version=device["browser_version"],
            os_name=device["os_name"],
            os_version=device["os_version"],
        )
        csrf_token = self.csrf_for(refresh_token)
        access_token = self._create_access_token(user, session)
        return IssuedTokens(
            access_token=access_token,
            refresh_token=refresh_token,
            csrf_token=csrf_token,
            expires_in=self._settings.auth_access_token_minutes * 60,
            onboarding_status=user.onboarding_status.value,
            session=session,
        )

    async def _create_registration_session(
        self,
        user: UserDocument,
        *,
        user_agent: str | None = None,
    ) -> IssuedTokens:
        session_id = ObjectId()
        expires_at = utc_now() + timedelta(
            minutes=self._settings.auth_access_token_minutes
        )
        placeholder_refresh = secrets.token_urlsafe(32)
        from app.modules.auth.device_info import summarize_user_agent

        device = summarize_user_agent(user_agent)
        session = await self._sessions.create(
            session_id=session_id,
            user_id=user.id,
            refresh_generation=0,
            refresh_token_digest=self._refresh_digest(placeholder_refresh),
            identity_digest=self._user_identity_digest(user),
            expires_at=expires_at,
            device_type=device["device_type"] or "unknown",
            browser_name=device["browser_name"],
            browser_version=device["browser_version"],
            os_name=device["os_name"],
            os_version=device["os_version"],
        )
        access_token = self._create_access_token(
            user,
            session,
            scope="registration",
        )
        return IssuedTokens(
            access_token=access_token,
            refresh_token="",
            csrf_token="",
            expires_in=self._settings.auth_access_token_minutes * 60,
            onboarding_status=user.onboarding_status.value,
            session=session,
        )

    async def authenticate_access_token(self, token: str) -> AuthPrincipal:
        claims = self._decode_token(token, "access")
        user_id = self._object_id_claim(claims, "sub")
        session_id = self._object_id_claim(claims, "sid")
        scope = claims.get("scope", "full")
        if scope not in {"full", "registration"}:
            raise HTTPException(status_code=401, detail="Authentication required")
        session = await self._sessions.get(session_id)
        user = await self._users.get(user_id)
        now = utc_now()
        if (
            session is None
            or user is None
            or session.user_id != user_id
            or session.revoked_at is not None
            or session.expires_at <= now
            or not compare_digest(
                session.identity_digest,
                self._user_identity_digest(user),
            )
        ):
            raise HTTPException(status_code=401, detail="Authentication required")
        idle_cutoff = now - timedelta(minutes=self._settings.auth_idle_session_minutes)
        if session.last_used_at < idle_cutoff:
            raise HTTPException(status_code=401, detail="Authentication required")
        if scope == "registration":
            if (
                user.status is not UserStatus.PENDING
                or user.email_verified_at is None
                or user.onboarding_status
                not in {
                    OnboardingStatus.PENDING_PHONE_VERIFICATION,
                    OnboardingStatus.PENDING_ONBOARDING,
                }
            ):
                raise HTTPException(status_code=401, detail="Authentication required")
        elif (
            user.status is not UserStatus.ACTIVE
            or user.email_verified_at is None
            or user.onboarding_status is not OnboardingStatus.COMPLETED
        ):
            raise HTTPException(status_code=401, detail="Authentication required")
        await self._sessions.touch(session.id)
        return AuthPrincipal(
            user=user,
            session=session,
            scope=scope,
        )

    def csrf_for(self, token: str) -> str:
        return hmac_sha256(self._jwt_key(), "browser_csrf_v1", token)

    async def _refresh_context(
        self, token: str
    ) -> tuple[UserDocument, AuthSessionDocument, int]:
        claims = self._decode_token(token, "refresh")
        user_id = self._object_id_claim(claims, "sub")
        session_id = self._object_id_claim(claims, "sid")
        generation_value = claims.get("gen")
        if not isinstance(generation_value, int) or isinstance(generation_value, bool):
            raise HTTPException(
                status_code=401,
                detail="Authentication required",
            )
        generation = generation_value
        session = await self._sessions.get(session_id)
        user = await self._users.get(user_id)
        now = utc_now()
        if (
            session is None
            or user is None
            or session.user_id != user_id
            or session.revoked_at is not None
            or session.expires_at <= now
            or user.status is not UserStatus.ACTIVE
            or user.email_verified_at is None
            or not compare_digest(
                session.identity_digest,
                self._user_identity_digest(user),
            )
        ):
            raise HTTPException(status_code=401, detail="Authentication required")
        idle_cutoff = now - timedelta(minutes=self._settings.auth_idle_session_minutes)
        if session.last_used_at < idle_cutoff:
            raise HTTPException(status_code=401, detail="Authentication required")
        return user, session, generation

    async def bootstrap_csrf(self, token: str) -> str:
        _, session, generation = await self._refresh_context(token)
        if session.refresh_generation != generation or not compare_digest(
            session.refresh_token_digest, self._refresh_digest(token)
        ):
            raise HTTPException(401, "Authentication required")
        return self.csrf_for(token)

    async def refresh(
        self,
        token: str,
        *,
        client_ip: str,
        request_id: str,
    ) -> IssuedTokens:
        user, session, generation = await self._refresh_context(token)
        session_id = session.id
        await self._check_rate_limits(
            scope="session_refresh",
            identity=str(user.id),
            client_ip=client_ip,
            request_id=request_id,
        )
        next_token = self._create_refresh_token(
            user,
            session_id,
            generation + 1,
            session.expires_at,
        )
        rotated = await self._sessions.rotate(
            session_id,
            generation=generation,
            presented_digest=self._refresh_digest(token),
            next_digest=self._refresh_digest(next_token),
            expires_at=session.expires_at,
        )
        if rotated is None:
            await self._revoke_with_notice(
                user_id=user.id,
                session_id=session_id,
                event="refresh_reuse",
                request_id=request_id,
                client_ip=client_ip,
            )
            raise HTTPException(status_code=401, detail="Authentication required")
        return IssuedTokens(
            access_token=self._create_access_token(user, rotated),
            refresh_token=next_token,
            csrf_token=self.csrf_for(next_token),
            expires_in=self._settings.auth_access_token_minutes * 60,
            onboarding_status=user.onboarding_status.value,
            session=rotated,
        )

    async def revoke_session(
        self,
        session_id: MongoObjectId,
        *,
        user_id: MongoObjectId,
        request_id: str,
        client_ip: str,
    ) -> None:
        revoked = await self._sessions.revoke(session_id, reason="logout")
        if revoked:
            await self._audit_event(
                event_type=AuthAuditEventType.SESSION_REVOKED,
                outcome="success",
                request_id=request_id,
                identity=str(user_id),
                client_ip=client_ip,
                user_id=user_id,
                reason_code="logout",
            )

    async def request_contact_change(
        self,
        *,
        principal: AuthPrincipal,
        purpose: ContactChangePurpose,
        new_identity: str,
        client_ip: str,
        request_id: str,
    ) -> tuple[str, str]:
        user = principal.user
        if (
            user.status is not UserStatus.ACTIVE
            or user.deleted_at is not None
            or user.onboarding_status is not OnboardingStatus.COMPLETED
            or principal.scope != "full"
        ):
            raise HTTPException(status_code=403, detail="Account is not eligible")
        self._require_recent_auth(principal)

        if purpose is ContactChangePurpose.EMAIL:
            normalized = new_identity.strip().casefold()
            try:
                RegistrationEmailOtpRequest.model_validate(
                    {
                        "email": normalized,
                        "first_name": user.first_name or "Customer",
                        "last_name": user.last_name or "Account",
                        "country_code": user.country_code or "GB",
                        "company_website": str(
                            user.company_website or "https://example.org"
                        ),
                        "phone_number": user.phone_number or "+447911123456",
                        "terms_accepted": True,
                    }
                )
            except Exception as exc:
                raise HTTPException(
                    status_code=422, detail="Invalid email address"
                ) from exc
            channel = OtpChannel.EMAIL
            otp_purpose = OtpPurpose.CONTACT_EXISTING_EMAIL
            current_identity = user.normalized_email
            target_identity = normalized
        else:
            import phonenumbers

            try:
                parsed = phonenumbers.parse(new_identity, user.country_code or None)
            except phonenumbers.NumberParseException as exc:
                raise HTTPException(
                    status_code=422, detail="Invalid mobile number"
                ) from exc
            if not phonenumbers.is_valid_number(parsed) or (
                user.country_code
                and parsed.country_code
                != phonenumbers.country_code_for_region(user.country_code)
            ):
                raise HTTPException(status_code=422, detail="Invalid mobile number")
            target_identity = phonenumbers.format_number(
                parsed,
                phonenumbers.PhoneNumberFormat.E164,
            )
            channel = OtpChannel.PHONE
            otp_purpose = OtpPurpose.CONTACT_EXISTING_MOBILE
            current_identity = user.phone_number or ""

        # Enforce rate limits and cooldown by user, target contact, and IP
        # (never by operation_id) so creating new operations cannot bypass limits.
        await self._check_rate_limits(
            scope=f"contact_change_request:{purpose.value}",
            identity=str(user.id),
            client_ip=client_ip,
            request_id=request_id,
        )
        await self._check_rate_limits(
            scope=f"contact_change_target:{purpose.value}",
            identity=target_identity,
            client_ip=client_ip,
            request_id=request_id,
        )
        await self._check_cooldown(
            otp_purpose,
            str(user.id),
            client_ip=client_ip,
            request_id=request_id,
        )

        # Do not check target uniqueness synchronously here: return the same
        # generic response shape to prevent account enumeration. Uniqueness is
        # checked only after the existing contact is verified, before creating
        # or enqueueing the new-contact OTP.
        operation_id = secrets.token_urlsafe(24)
        stage = ContactChangeStage.EXISTING
        challenge_id = secrets.token_urlsafe(24)
        code = f"{secrets.randbelow(10**OTP_LENGTH):0{OTP_LENGTH}d}"
        expires_at = utc_now() + timedelta(seconds=self._settings.auth_otp_ttl_seconds)
        otp_digest = self._otp_digest(challenge_id, user.id, code)
        current_digest = self._identity_digest(current_identity)
        target_digest = self._identity_digest(target_identity)
        target_encrypted = self._delivery_cipher.encrypt(
            kind="identity",
            challenge_id=challenge_id,
            channel=channel.value,
            purpose=otp_purpose.value,
            value=target_identity,
        )
        slot = await self._active_challenges.supersede(
            identity_digest=current_digest,
            channel=channel,
            purpose=otp_purpose,
            challenge_id=challenge_id,
            user_id=user.id,
            otp_digest=otp_digest,
            expires_at=expires_at,
            contact_change_id=operation_id,
            contact_stage=stage.value,
        )
        await self._outbox.cancel_pending(
            identity_digest=current_digest,
            channel=channel,
            purpose=otp_purpose,
            before_generation=slot.generation,
        )
        await self._contact_changes.create(
            challenge_id=challenge_id,
            user_id=user.id,
            purpose=purpose,
            operation_id=operation_id,
            stage=stage,
            current_identity_hash=current_digest,
            target_identity_hash=target_digest,
            target_identity_encrypted=target_encrypted,
            otp_digest=otp_digest,
            expires_at=expires_at,
        )
        encrypted_code = self._delivery_cipher.encrypt(
            kind="otp",
            challenge_id=challenge_id,
            channel=channel.value,
            purpose=otp_purpose.value,
            value=code,
        )
        await self._outbox.create_delivery(
            challenge_id=challenge_id,
            generation=slot.generation,
            user_id=user.id,
            channel=channel,
            purpose=otp_purpose,
            identity_digest=current_digest,
            otp_digest=otp_digest,
            encrypted_code=encrypted_code,
            request_id=request_id,
            ip_hash=self._ip_digest(client_ip),
            expires_at=expires_at,
            contact_change_id=operation_id,
            contact_stage=stage.value,
        )
        await self._audit_event(
            event_type=AuthAuditEventType.CONTACT_CHANGE_REQUESTED,
            request_id=request_id,
            identity=str(user.id),
            client_ip=client_ip,
            user_id=user.id,
            outcome="success",
            reason_code=f"{purpose.value}_contact_change_requested",
        )
        return operation_id, challenge_id

    async def _issue_contact_change_new_stage(
        self,
        *,
        user_id: MongoObjectId,
        operation_id: str,
        purpose: ContactChangePurpose,
        current_identity: str,
        target_identity: str,
        client_ip: str,
        request_id: str,
        session: AsyncClientSession | None = None,
    ) -> str:
        client = getattr(self._database, "client", None)
        start_session = getattr(client, "start_session", None)
        if start_session is None or not callable(start_session):
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(user_id),
                client_ip=client_ip,
                user_id=user_id,
                outcome="failure",
                reason_code="contact_change_transaction_unavailable",
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Contact change is unavailable",
            )

        new_channel = (
            OtpChannel.EMAIL
            if purpose is ContactChangePurpose.EMAIL
            else OtpChannel.PHONE
        )
        new_otp_purpose = (
            OtpPurpose.CONTACT_NEW_EMAIL
            if purpose is ContactChangePurpose.EMAIL
            else OtpPurpose.CONTACT_NEW_MOBILE
        )
        new_challenge_id = secrets.token_urlsafe(24)
        new_code = f"{secrets.randbelow(10**OTP_LENGTH):0{OTP_LENGTH}d}"
        expires_at = utc_now() + timedelta(seconds=self._settings.auth_otp_ttl_seconds)
        new_otp_digest = self._otp_digest(new_challenge_id, user_id, new_code)
        current_digest = self._identity_digest(current_identity)
        target_digest = self._identity_digest(target_identity)
        target_encrypted = self._delivery_cipher.encrypt(
            kind="identity",
            challenge_id=new_challenge_id,
            channel=new_channel.value,
            purpose=new_otp_purpose.value,
            value=target_identity,
        )
        new_encrypted_code = self._delivery_cipher.encrypt(
            kind="otp",
            challenge_id=new_challenge_id,
            channel=new_channel.value,
            purpose=new_otp_purpose.value,
            value=new_code,
        )

        async def _apply_in_txn(txn_session: AsyncClientSession) -> str:
            slot = await self._active_challenges.supersede(
                identity_digest=target_digest,
                channel=new_channel,
                purpose=new_otp_purpose,
                challenge_id=new_challenge_id,
                user_id=user_id,
                otp_digest=new_otp_digest,
                expires_at=expires_at,
                contact_change_id=operation_id,
                contact_stage=ContactChangeStage.NEW.value,
                session=txn_session,
            )
            await self._outbox.cancel_pending(
                identity_digest=target_digest,
                channel=new_channel,
                purpose=new_otp_purpose,
                before_generation=slot.generation,
                session=txn_session,
            )
            await self._contact_changes.create(
                challenge_id=new_challenge_id,
                user_id=user_id,
                purpose=purpose,
                operation_id=operation_id,
                stage=ContactChangeStage.NEW,
                current_identity_hash=current_digest,
                target_identity_hash=target_digest,
                target_identity_encrypted=target_encrypted,
                otp_digest=new_otp_digest,
                expires_at=expires_at,
                session=txn_session,
            )
            await self._outbox.create_delivery(
                challenge_id=new_challenge_id,
                generation=slot.generation,
                user_id=user_id,
                channel=new_channel,
                purpose=new_otp_purpose,
                identity_digest=target_digest,
                otp_digest=new_otp_digest,
                encrypted_code=new_encrypted_code,
                encrypted_identity=target_encrypted,
                request_id=request_id,
                ip_hash=self._ip_digest(client_ip),
                expires_at=expires_at,
                contact_change_id=operation_id,
                contact_stage=ContactChangeStage.NEW.value,
                session=txn_session,
            )
            await self._audit_event(
                event_type=AuthAuditEventType.VERIFICATION_SUCCEEDED,
                request_id=request_id,
                identity=str(user_id),
                client_ip=client_ip,
                user_id=user_id,
                outcome="success",
                reason_code="existing_contact_verified",
                session=txn_session,
            )
            return new_challenge_id

        if session is not None:
            return await _apply_in_txn(session)

        async with start_session() as txn:
            try:
                return str(await txn.with_transaction(_apply_in_txn))
            except OperationFailure as exc:
                if exc.code == 20:
                    await self._audit_event(
                        event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                        request_id=request_id,
                        identity=str(user_id),
                        client_ip=client_ip,
                        user_id=user_id,
                        outcome="failure",
                        reason_code="contact_change_transaction_unavailable",
                    )
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Contact change is unavailable",
                    ) from None
                raise

    async def verify_contact_change_by_challenge(
        self,
        *,
        principal: AuthPrincipal,
        operation_id: str,
        challenge_id: str,
        code: str,
        client_ip: str,
        request_id: str,
    ) -> tuple[ContactChangeStage, str | None]:
        self._require_recent_auth(principal)
        await self._check_rate_limits(
            scope="contact_change_verify",
            identity=str(principal.user.id),
            client_ip=client_ip,
            request_id=request_id,
        )
        challenge = await self._active_challenges.get_by_challenge_id(challenge_id)
        if (
            challenge is None
            or challenge.user_id != principal.user.id
            or challenge.contact_change_id != operation_id
            or challenge.contact_stage not in {"existing", "new"}
        ):
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(principal.user.id),
                client_ip=client_ip,
                user_id=principal.user.id,
                outcome="failure",
                reason_code="contact_change_challenge_mismatch",
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        stage = (
            ContactChangeStage.EXISTING
            if challenge.contact_stage == "existing"
            else ContactChangeStage.NEW
        )
        purpose = (
            ContactChangePurpose.EMAIL
            if challenge.purpose
            in {OtpPurpose.CONTACT_EXISTING_EMAIL, OtpPurpose.CONTACT_NEW_EMAIL}
            else ContactChangePurpose.MOBILE
        )
        continuation, _ = await self.verify_contact_change(
            principal=principal,
            operation_id=operation_id,
            challenge_id=challenge_id,
            code=code,
            purpose=purpose,
            stage=stage,
            client_ip=client_ip,
            request_id=request_id,
            _rate_limit_checked=True,
        )
        return stage, continuation

    async def verify_contact_change(
        self,
        *,
        principal: AuthPrincipal,
        operation_id: str,
        challenge_id: str,
        code: str,
        purpose: ContactChangePurpose,
        stage: ContactChangeStage,
        client_ip: str,
        request_id: str,
        _rate_limit_checked: bool = False,
    ) -> tuple[str | None, ContactChangeStage]:
        self._require_recent_auth(principal)
        if not _rate_limit_checked:
            await self._check_rate_limits(
                scope="contact_change_verify",
                identity=str(principal.user.id),
                client_ip=client_ip,
                request_id=request_id,
            )
        if (
            stage is ContactChangeStage.NEW
            and not await self._contact_changes.existing_verified(
                operation_id=operation_id,
                user_id=principal.user.id,
                purpose=purpose,
            )
        ):
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(principal.user.id),
                client_ip=client_ip,
                user_id=principal.user.id,
                outcome="failure",
                reason_code="contact_change_existing_stage_not_verified",
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        challenge = await self._active_challenges.get_by_challenge_id(challenge_id)
        if (
            challenge is None
            or challenge.user_id != principal.user.id
            or challenge.contact_change_id != operation_id
            or challenge.contact_stage != stage.value
        ):
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(principal.user.id),
                client_ip=client_ip,
                user_id=principal.user.id,
                outcome="failure",
                reason_code="contact_change_challenge_mismatch",
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        digest = self._otp_digest(challenge_id, principal.user.id, code)
        if stage is ContactChangeStage.EXISTING:
            client = getattr(self._database, "client", None)
            start_session = getattr(client, "start_session", None)
            if start_session is None or not callable(start_session):
                await self._audit_event(
                    event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                    request_id=request_id,
                    identity=str(principal.user.id),
                    client_ip=client_ip,
                    user_id=principal.user.id,
                    outcome="failure",
                    reason_code="contact_change_transaction_unavailable",
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Contact change is unavailable",
                )

            async def _existing_txn(txn_session: AsyncClientSession) -> str:
                tx_consumed = await self._active_challenges.consume(
                    challenge_id,
                    generation=challenge.generation,
                    otp_digest=digest,
                    maximum_attempts=self._settings.auth_otp_max_attempts,
                    session=txn_session,
                )
                if tx_consumed is None:
                    return "invalid_otp"
                tx_record = await self._contact_changes.consume(
                    challenge_id=challenge_id,
                    user_id=principal.user.id,
                    purpose=purpose,
                    operation_id=operation_id,
                    stage=stage,
                    otp_digest=digest,
                    maximum_attempts=self._settings.auth_otp_max_attempts,
                    session=txn_session,
                )
                if tx_record is None:
                    return "record_mismatch"
                if tx_record.target_identity_encrypted is None:
                    return "missing_target"
                existing_channel = (
                    "email" if purpose is ContactChangePurpose.EMAIL else "phone"
                )
                existing_purpose = (
                    OtpPurpose.CONTACT_EXISTING_EMAIL.value
                    if purpose is ContactChangePurpose.EMAIL
                    else OtpPurpose.CONTACT_EXISTING_MOBILE.value
                )
                try:
                    target_identity = self._delivery_cipher.decrypt(
                        tx_record.target_identity_encrypted,
                        kind="identity",
                        challenge_id=challenge_id,
                        channel=existing_channel,
                        purpose=existing_purpose,
                    )
                except Exception:
                    return "target_decryption_failed"
                current_identity = (
                    principal.user.normalized_email
                    if purpose is ContactChangePurpose.EMAIL
                    else principal.user.phone_number or ""
                )
                try:
                    existing_owner = (
                        await self._users.get_by_email(target_identity)
                        if purpose is ContactChangePurpose.EMAIL
                        else await self._users.get_by_phone(target_identity)
                    )
                    occupied = existing_owner is not None
                except InvalidStoredIdentity:
                    occupied = True
                if occupied:
                    await self._audit_event(
                        event_type=AuthAuditEventType.VERIFICATION_SUCCEEDED,
                        request_id=request_id,
                        identity=str(principal.user.id),
                        client_ip=client_ip,
                        user_id=principal.user.id,
                        outcome="success",
                        reason_code="contact_change_target_unavailable",
                        session=txn_session,
                    )
                    # Keep occupied destinations indistinguishable.
                    return "issued:" + secrets.token_urlsafe(24)
                next_id = await self._issue_contact_change_new_stage(
                    user_id=principal.user.id,
                    operation_id=operation_id,
                    purpose=purpose,
                    current_identity=current_identity,
                    target_identity=target_identity,
                    client_ip=client_ip,
                    request_id=request_id,
                    session=txn_session,
                )
                return "issued:" + next_id

            async with start_session() as txn:
                try:
                    outcome = str(await txn.with_transaction(_existing_txn))
                except OperationFailure as exc:
                    if exc.code == 20:
                        await self._audit_event(
                            event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                            request_id=request_id,
                            identity=str(principal.user.id),
                            client_ip=client_ip,
                            user_id=principal.user.id,
                            outcome="failure",
                            reason_code="contact_change_transaction_unavailable",
                        )
                        raise HTTPException(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Contact change is unavailable",
                        ) from None
                    raise
            if outcome.startswith("issued:"):
                return outcome.removeprefix("issued:"), ContactChangeStage.NEW
            if outcome == "invalid_otp":
                await self._active_challenges.increment_attempt(
                    challenge_id,
                    generation=challenge.generation,
                    maximum_attempts=self._settings.auth_otp_max_attempts,
                )
                await self._contact_changes.increment_attempt(
                    challenge_id=challenge_id,
                    user_id=principal.user.id,
                    purpose=purpose,
                    operation_id=operation_id,
                    stage=stage,
                    maximum_attempts=self._settings.auth_otp_max_attempts,
                )
            reason_map = {
                "invalid_otp": "contact_change_invalid_otp",
                "record_mismatch": "contact_change_record_mismatch",
                "missing_target": "contact_change_missing_target",
                "target_decryption_failed": "contact_change_target_decryption_failed",
            }
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(principal.user.id),
                client_ip=client_ip,
                user_id=principal.user.id,
                outcome="failure",
                reason_code=reason_map.get(outcome, "contact_change_invalid_otp"),
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")

        client = getattr(self._database, "client", None)
        start_session = getattr(client, "start_session", None)
        if start_session is None or not callable(start_session):
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(principal.user.id),
                client_ip=client_ip,
                user_id=principal.user.id,
                outcome="failure",
                reason_code="contact_change_transaction_unavailable",
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Contact change is unavailable",
            )

        old_identity = (
            principal.user.normalized_email
            if purpose is ContactChangePurpose.EMAIL
            else principal.user.phone_number or ""
        )

        class _AbortNewStage(Exception):
            def __init__(self, reason: str) -> None:
                self.reason = reason

        async def _new_stage_txn(txn_session: AsyncClientSession) -> str:
            tx_consumed = await self._active_challenges.consume(
                challenge_id,
                generation=challenge.generation,
                otp_digest=digest,
                maximum_attempts=self._settings.auth_otp_max_attempts,
                session=txn_session,
            )
            if tx_consumed is None:
                raise _AbortNewStage("invalid_otp")
            tx_record = await self._contact_changes.consume(
                challenge_id=challenge_id,
                user_id=principal.user.id,
                purpose=purpose,
                operation_id=operation_id,
                stage=stage,
                otp_digest=digest,
                maximum_attempts=self._settings.auth_otp_max_attempts,
                session=txn_session,
            )
            if tx_record is None:
                raise _AbortNewStage("record_mismatch")
            if tx_record.target_identity_encrypted is None:
                raise _AbortNewStage("missing_target")
            try:
                target = self._delivery_cipher.decrypt(
                    tx_record.target_identity_encrypted,
                    kind="identity",
                    challenge_id=challenge_id,
                    channel=(
                        "email" if purpose is ContactChangePurpose.EMAIL else "phone"
                    ),
                    purpose=(
                        OtpPurpose.CONTACT_NEW_EMAIL.value
                        if purpose is ContactChangePurpose.EMAIL
                        else OtpPurpose.CONTACT_NEW_MOBILE.value
                    ),
                )
            except Exception as exc:
                raise _AbortNewStage("target_decryption_failed") from exc
            replaced = await self._apply_contact_change_completion(
                user_id=principal.user.id,
                operation_id=operation_id,
                purpose=purpose,
                old_identity=old_identity,
                target_identity=target,
                client_ip=client_ip,
                request_id=request_id,
                session=txn_session,
            )
            if not replaced:
                raise _AbortNewStage("replacement_failed")
            return "ok"

        async with start_session() as txn:
            try:
                outcome = str(await txn.with_transaction(_new_stage_txn))
            except _AbortNewStage as aborted:
                outcome = aborted.reason
            except OperationFailure as exc:
                if exc.code == 20:
                    await self._audit_event(
                        event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                        request_id=request_id,
                        identity=str(principal.user.id),
                        client_ip=client_ip,
                        user_id=principal.user.id,
                        outcome="failure",
                        reason_code="contact_change_transaction_unavailable",
                    )
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Contact change is unavailable",
                    ) from None
                raise

        if outcome == "ok":
            return None, ContactChangeStage.NEW
        if outcome == "invalid_otp":
            await self._active_challenges.increment_attempt(
                challenge_id,
                generation=challenge.generation,
                maximum_attempts=self._settings.auth_otp_max_attempts,
            )
            await self._contact_changes.increment_attempt(
                challenge_id=challenge_id,
                user_id=principal.user.id,
                purpose=purpose,
                operation_id=operation_id,
                stage=stage,
                maximum_attempts=self._settings.auth_otp_max_attempts,
            )
        if outcome == "replacement_failed":
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(principal.user.id),
                client_ip=client_ip,
                user_id=principal.user.id,
                outcome="failure",
                reason_code="contact_change_replacement_failed",
            )
            raise HTTPException(
                status_code=409, detail="Contact change could not be completed"
            )
        reason_map = {
            "invalid_otp": "contact_change_invalid_otp",
            "record_mismatch": "contact_change_record_mismatch",
            "missing_target": "contact_change_missing_target",
            "target_decryption_failed": "contact_change_target_decryption_failed",
        }
        await self._audit_event(
            event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
            request_id=request_id,
            identity=str(principal.user.id),
            client_ip=client_ip,
            user_id=principal.user.id,
            outcome="failure",
            reason_code=reason_map.get(outcome, "contact_change_invalid_otp"),
        )
        raise HTTPException(status_code=400, detail="Invalid or expired code")

    def _contact_change_notification_id(
        self,
        *,
        operation_id: str,
        user_id: MongoObjectId,
        role: Literal["old", "new"],
    ) -> str:
        return hmac_sha256(
            self._secret("auth_otp_secret"),
            "contact_change_notification",
            f"{operation_id}:{user_id}:{role}",
        )

    @staticmethod
    def _contact_change_notification_targets(
        *,
        old_identity: str,
        target_identity: str,
    ) -> list[tuple[Literal["old", "new"], str]]:
        targets: list[tuple[Literal["old", "new"], str]] = []
        seen: set[str] = set()
        for role, recipient in (("old", old_identity), ("new", target_identity)):
            if not recipient or recipient in seen:
                continue
            seen.add(recipient)
            targets.append((cast(Literal["old", "new"], role), recipient))
        return targets

    async def _enqueue_notice(
        self,
        *,
        user_id: MongoObjectId,
        operation_id: str,
        notification_id: str,
        channel: NotificationChannel,
        recipient: str,
        message: str,
        session: AsyncClientSession | None,
    ) -> bool:
        binding = notification_binding(operation_id, user_id)

        def encrypt(field: str, value: str) -> str:
            return self._delivery_cipher.encrypt(
                kind="identity",
                challenge_id=notification_id,
                channel=channel.value,
                purpose=f"security_notification_{field}{binding}",
                value=value,
            )

        return await self._notifications.enqueue_if_absent(
            notification_id=notification_id,
            contact_change_id=operation_id,
            user_id=user_id,
            channel=channel,
            encrypted_recipient=encrypt("recipient", recipient),
            encrypted_message=encrypt("message", message),
            expires_at=utc_now() + timedelta(days=1),
            session=session,
        )

    async def _account_notice(
        self,
        *,
        user: UserDocument,
        operation_id: str,
        event: str,
        session: AsyncClientSession | None,
    ) -> str | None:
        if (
            user.status is not UserStatus.ACTIVE
            or user.deleted_at is not None
            or user.email_verified_at is None
            or not user.normalized_email
        ):
            return None
        notification_id = hmac_sha256(
            self._secret("auth_otp_secret"),
            "account_security_notification",
            f"{operation_id}:{user.id}:{event}",
        )
        message = encode_email_payload(
            account_notice_email(
                event=event, support_email=self._settings.transactional_support_email
            ),
            event="account_security",
            metadata={"event_type": event},
        )
        inserted = await self._enqueue_notice(
            user_id=user.id,
            operation_id=operation_id,
            notification_id=notification_id,
            channel=NotificationChannel.EMAIL,
            recipient=user.normalized_email,
            message=message,
            session=session,
        )
        return notification_id if inserted else None

    async def _persist_contact_change_notifications(
        self,
        *,
        user: UserDocument,
        operation_id: str,
        purpose: ContactChangePurpose,
        old_identity: str,
        target_identity: str,
        session: AsyncClientSession | None = None,
    ) -> list[str]:
        channel = (
            NotificationChannel.EMAIL
            if purpose is ContactChangePurpose.EMAIL
            else NotificationChannel.SMS
        )
        created_ids: list[str] = []
        for role, recipient in self._contact_change_notification_targets(
            old_identity=old_identity, target_identity=target_identity
        ):
            notification_id = self._contact_change_notification_id(
                operation_id=operation_id, user_id=user.id, role=role
            )
            message = (
                encode_email_payload(
                    contact_change_email(
                        recipient_role=role,
                        support_email=self._settings.transactional_support_email,
                    ),
                    event="contact_change",
                    metadata={"recipient_role": role},
                )
                if channel is NotificationChannel.EMAIL
                else "A registered contact for your account was changed."
            )
            if await self._enqueue_notice(
                user_id=user.id,
                operation_id=operation_id,
                notification_id=notification_id,
                channel=channel,
                recipient=recipient,
                message=message,
                session=session,
            ):
                created_ids.append(notification_id)
        if purpose is ContactChangePurpose.MOBILE:
            account_id = await self._account_notice(
                user=user,
                operation_id=operation_id,
                event="mobile_changed",
                session=session,
            )
            if account_id:
                created_ids.append(account_id)
        return created_ids

    async def _ensure_contact_change_success_audit(
        self,
        *,
        user_id: MongoObjectId,
        purpose: ContactChangePurpose,
        client_ip: str,
        request_id: str,
        session: AsyncClientSession | None = None,
    ) -> bool:
        exists = (
            await self._audit.has_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_SUCCEEDED,
                request_id=request_id,
                actor_user_id=user_id,
            )
            if session is None
            else await self._audit.has_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_SUCCEEDED,
                request_id=request_id,
                actor_user_id=user_id,
                session=session,
            )
        )
        if exists:
            return False
        await self._audit_event(
            event_type=AuthAuditEventType.CONTACT_CHANGE_SUCCEEDED,
            request_id=request_id,
            identity=str(user_id),
            client_ip=client_ip,
            user_id=user_id,
            outcome="success",
            reason_code=f"{purpose.value}_contact_change_completed",
            session=session,
        )
        return True

    async def _apply_contact_change_completion(
        self,
        *,
        user_id: MongoObjectId,
        operation_id: str,
        purpose: ContactChangePurpose,
        old_identity: str,
        target_identity: str,
        client_ip: str,
        request_id: str,
        session: AsyncClientSession,
    ) -> bool:
        if purpose is ContactChangePurpose.EMAIL:
            updated = await self._users.replace_email(
                user_id,
                expected_email=old_identity,
                new_email=target_identity,
                session=session,
            )
        else:
            updated = await self._users.replace_phone(
                user_id,
                expected_phone=old_identity,
                new_phone=target_identity,
                session=session,
            )
        if updated is None:
            return False
        await self._sessions.revoke_for_user(
            user_id,
            reason="contact_changed",
            session=session,
        )
        await self._contact_changes.mark_completed(
            operation_id=operation_id,
            user_id=user_id,
            session=session,
        )
        await self._persist_contact_change_notifications(
            user=updated,
            operation_id=operation_id,
            purpose=purpose,
            old_identity=old_identity,
            target_identity=target_identity,
            session=session,
        )
        await self._ensure_contact_change_success_audit(
            user_id=user_id,
            purpose=purpose,
            client_ip=client_ip,
            request_id=request_id,
            session=session,
        )
        return True

    async def _complete_contact_change(
        self,
        *,
        user_id: MongoObjectId,
        operation_id: str,
        purpose: ContactChangePurpose,
        old_identity: str,
        target_identity: str,
        client_ip: str,
        request_id: str,
    ) -> bool:
        client = getattr(self._database, "client", None)
        start_session = getattr(client, "start_session", None)
        if start_session is None or not callable(start_session):
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(user_id),
                client_ip=client_ip,
                user_id=user_id,
                outcome="failure",
                reason_code="contact_change_transaction_unavailable",
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Contact change is unavailable",
            )

        async with start_session() as session:

            async def _callback(txn_session: AsyncClientSession) -> bool:
                return await self._apply_contact_change_completion(
                    user_id=user_id,
                    operation_id=operation_id,
                    purpose=purpose,
                    old_identity=old_identity,
                    target_identity=target_identity,
                    client_ip=client_ip,
                    request_id=request_id,
                    session=txn_session,
                )

            try:
                return bool(await session.with_transaction(_callback))
            except OperationFailure as exc:
                if exc.code == 20:
                    await self._audit_event(
                        event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                        request_id=request_id,
                        identity=str(user_id),
                        client_ip=client_ip,
                        user_id=user_id,
                        outcome="failure",
                        reason_code="contact_change_transaction_unavailable",
                    )
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Contact change is unavailable",
                    ) from None
                raise

    async def queue_contact_change_notifications(
        self,
        *,
        principal: AuthPrincipal,
        operation_id: str,
        purpose: ContactChangePurpose,
        target_identity: str,
    ) -> None:
        old_identity = (
            principal.user.normalized_email
            if purpose is ContactChangePurpose.EMAIL
            else principal.user.phone_number or ""
        )
        await self._persist_contact_change_notifications(
            user=principal.user,
            operation_id=operation_id,
            purpose=purpose,
            old_identity=old_identity,
            target_identity=target_identity,
        )

    async def recover_contact_change(
        self,
        *,
        user_id: MongoObjectId,
        operation_id: str,
        purpose: ContactChangePurpose,
        old_identity: str,
        target_identity: str,
        request_id: str,
        client_ip: str = "",
        actor_principal: AuthPrincipal | None = None,
    ) -> dict[str, object]:
        if actor_principal is not None and (
            actor_principal.scope != "full" or actor_principal.user.id != user_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized",
            )
        client = getattr(self._database, "client", None)
        start_session = getattr(client, "start_session", None)
        if start_session is None or not callable(start_session):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Contact change recovery is unavailable",
            )

        normalized_old = (
            old_identity.strip().casefold()
            if purpose is ContactChangePurpose.EMAIL
            else old_identity
        )
        expected_target = (
            target_identity.strip().casefold()
            if purpose is ContactChangePurpose.EMAIL
            else target_identity
        )
        expected_old_hash = self._identity_digest(normalized_old)
        expected_target_hash = self._identity_digest(expected_target)

        async def _recover_in_txn(
            txn_session: AsyncClientSession,
        ) -> dict[str, object]:
            user = await self._users.get(user_id, session=txn_session)
            if user is None or user.deleted_at is not None:
                return {
                    "recovered": False,
                    "reason": "user_unavailable",
                    "notifications_created": 0,
                    "notification_ids": [],
                    "audit_created": False,
                }
            existing_stage = await self._contact_changes.get_operation_stage(
                operation_id=operation_id,
                user_id=user_id,
                purpose=purpose,
                stage=ContactChangeStage.EXISTING,
                session=txn_session,
            )
            new_stage = await self._contact_changes.get_operation_stage(
                operation_id=operation_id,
                user_id=user_id,
                purpose=purpose,
                stage=ContactChangeStage.NEW,
                session=txn_session,
            )
            if (
                existing_stage is None
                or new_stage is None
                or existing_stage.invalidated_at is not None
                or new_stage.invalidated_at is not None
                or existing_stage.consumed_at is None
                or new_stage.consumed_at is None
            ):
                return {
                    "recovered": False,
                    "reason": "operation_not_verified",
                    "notifications_created": 0,
                    "notification_ids": [],
                    "audit_created": False,
                }
            if existing_stage.completed_at is None and new_stage.completed_at is None:
                return {
                    "recovered": False,
                    "reason": "operation_not_completed",
                    "notifications_created": 0,
                    "notification_ids": [],
                    "audit_created": False,
                }
            if not compare_digest(
                new_stage.current_identity_hash, expected_old_hash
            ) or not compare_digest(
                new_stage.target_identity_hash, expected_target_hash
            ):
                return {
                    "recovered": False,
                    "reason": "operation_identity_mismatch",
                    "notifications_created": 0,
                    "notification_ids": [],
                    "audit_created": False,
                }
            current_value = (
                user.normalized_email
                if purpose is ContactChangePurpose.EMAIL
                else user.phone_number or ""
            )
            if not current_value or current_value != expected_target:
                return {
                    "recovered": False,
                    "reason": "contact_change_not_applied",
                    "notifications_created": 0,
                    "notification_ids": [],
                    "audit_created": False,
                }
            notification_ids = await self._persist_contact_change_notifications(
                user=user,
                operation_id=operation_id,
                purpose=purpose,
                old_identity=normalized_old,
                target_identity=expected_target,
                session=txn_session,
            )
            audit_created = await self._ensure_contact_change_success_audit(
                user_id=user_id,
                purpose=purpose,
                client_ip=client_ip,
                request_id=request_id,
                session=txn_session,
            )
            return {
                "recovered": True,
                "notifications_created": len(notification_ids),
                "notification_ids": notification_ids,
                "audit_created": audit_created,
            }

        async with start_session() as session:
            try:
                return cast(
                    dict[str, object],
                    await session.with_transaction(_recover_in_txn),
                )
            except OperationFailure as exc:
                if exc.code == 20:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Contact change recovery is unavailable",
                    ) from None
                raise

    async def resend_contact_change(
        self,
        *,
        principal: AuthPrincipal,
        operation_id: str,
        stage: ContactChangeStage,
        purpose: ContactChangePurpose,
        client_ip: str,
        request_id: str,
    ) -> str:
        self._require_recent_auth(principal)
        record = await self._contact_changes.get(
            operation_id=operation_id,
            user_id=principal.user.id,
            purpose=purpose,
            stage=stage,
        )
        if record is None:
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(principal.user.id),
                client_ip=client_ip,
                user_id=principal.user.id,
                outcome="failure",
                reason_code="contact_change_resend_invalid_operation",
            )
            raise HTTPException(status_code=400, detail="Invalid operation")
        if purpose is ContactChangePurpose.EMAIL:
            channel = OtpChannel.EMAIL
        else:
            channel = OtpChannel.PHONE
        otp_purpose = (
            OtpPurpose.CONTACT_EXISTING_EMAIL
            if purpose is ContactChangePurpose.EMAIL
            and stage is ContactChangeStage.EXISTING
            else OtpPurpose.CONTACT_NEW_EMAIL
            if purpose is ContactChangePurpose.EMAIL
            else OtpPurpose.CONTACT_EXISTING_MOBILE
            if stage is ContactChangeStage.EXISTING
            else OtpPurpose.CONTACT_NEW_MOBILE
        )
        await self._check_rate_limits(
            scope=f"contact_change_resend:{purpose.value}",
            identity=str(principal.user.id),
            client_ip=client_ip,
            request_id=request_id,
        )
        await self._check_cooldown(
            otp_purpose,
            str(principal.user.id),
            client_ip=client_ip,
            request_id=request_id,
        )
        target_identity: str | None = None
        if record.target_identity_encrypted is not None:
            try:
                target_identity = self._delivery_cipher.decrypt(
                    record.target_identity_encrypted,
                    kind="identity",
                    challenge_id=record.challenge_id,
                    channel=channel.value,
                    purpose=otp_purpose.value,
                )
            except Exception as exc:
                await self._audit_event(
                    event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                    request_id=request_id,
                    identity=str(principal.user.id),
                    client_ip=client_ip,
                    user_id=principal.user.id,
                    outcome="failure",
                    reason_code="contact_change_resend_target_decryption_failed",
                )
                raise HTTPException(
                    status_code=400, detail="Invalid operation"
                ) from exc
        elif stage is ContactChangeStage.NEW:
            await self._audit_event(
                event_type=AuthAuditEventType.CONTACT_CHANGE_FAILED,
                request_id=request_id,
                identity=str(principal.user.id),
                client_ip=client_ip,
                user_id=principal.user.id,
                outcome="failure",
                reason_code="contact_change_resend_missing_target",
            )
            raise HTTPException(status_code=400, detail="Invalid operation")
        if target_identity is not None:
            await self._check_rate_limits(
                scope=f"contact_change_target:{purpose.value}",
                identity=target_identity,
                client_ip=client_ip,
                request_id=request_id,
            )
        current_identity = (
            principal.user.normalized_email
            if purpose is ContactChangePurpose.EMAIL
            else principal.user.phone_number or ""
        )
        identity = (
            target_identity if stage is ContactChangeStage.NEW else current_identity
        )
        if not identity:
            raise HTTPException(status_code=400, detail="Invalid operation")
        identity_digest = self._identity_digest(identity)
        challenge_id = secrets.token_urlsafe(24)
        code = f"{secrets.randbelow(10**OTP_LENGTH):0{OTP_LENGTH}d}"
        expires_at = utc_now() + timedelta(seconds=self._settings.auth_otp_ttl_seconds)
        otp_digest = self._otp_digest(challenge_id, principal.user.id, code)
        slot = await self._active_challenges.supersede(
            identity_digest=identity_digest,
            channel=channel,
            purpose=otp_purpose,
            challenge_id=challenge_id,
            user_id=principal.user.id,
            otp_digest=otp_digest,
            expires_at=expires_at,
            contact_change_id=operation_id,
            contact_stage=stage.value,
        )
        await self._outbox.cancel_pending(
            identity_digest=identity_digest,
            channel=channel,
            purpose=otp_purpose,
            before_generation=slot.generation,
        )
        target_encrypted = None
        if target_identity is not None:
            target_encrypted = self._delivery_cipher.encrypt(
                kind="identity",
                challenge_id=challenge_id,
                channel=channel.value,
                purpose=otp_purpose.value,
                value=target_identity,
            )
        await self._contact_changes.invalidate_for_user(
            principal.user.id,
            purpose=purpose,
            operation_id=operation_id,
            stage=stage,
        )
        await self._contact_changes.create(
            challenge_id=challenge_id,
            user_id=principal.user.id,
            purpose=purpose,
            operation_id=operation_id,
            stage=stage,
            current_identity_hash=self._identity_digest(current_identity),
            target_identity_hash=(
                self._identity_digest(target_identity)
                if target_identity is not None
                else record.target_identity_hash
            ),
            target_identity_encrypted=target_encrypted,
            otp_digest=otp_digest,
            expires_at=expires_at,
        )
        await self._outbox.create_delivery(
            challenge_id=challenge_id,
            generation=slot.generation,
            user_id=principal.user.id,
            channel=channel,
            purpose=otp_purpose,
            identity_digest=identity_digest,
            otp_digest=otp_digest,
            encrypted_code=self._delivery_cipher.encrypt(
                kind="otp",
                challenge_id=challenge_id,
                channel=channel.value,
                purpose=otp_purpose.value,
                value=code,
            ),
            encrypted_identity=target_encrypted,
            request_id=request_id,
            ip_hash=self._ip_digest(client_ip),
            expires_at=expires_at,
            contact_change_id=operation_id,
            contact_stage=stage.value,
        )
        await self._audit_event(
            event_type=AuthAuditEventType.VERIFICATION_RESENT,
            request_id=request_id,
            identity=str(principal.user.id),
            client_ip=client_ip,
            user_id=principal.user.id,
            outcome="success",
            reason_code=f"{purpose.value}_contact_change_resend",
        )
        return challenge_id

    def _require_recent_auth(
        self,
        principal: AuthPrincipal,
        *,
        max_age_minutes: int = 15,
    ) -> None:
        auth_time = principal.session.last_reauthenticated_at or (
            principal.session.created_at
        )
        if utc_now() - auth_time > timedelta(minutes=max_age_minutes):
            raise HTTPException(
                status_code=401,
                detail="Recent authentication required",
            )

    async def request_step_up_otp(
        self,
        *,
        principal: AuthPrincipal,
        channel: OtpChannel,
        client_ip: str,
        request_id: str,
    ) -> str:
        user = principal.user
        if (
            principal.scope != "full"
            or user.status is not UserStatus.ACTIVE
            or user.deleted_at is not None
            or user.onboarding_status is not OnboardingStatus.COMPLETED
        ):
            raise HTTPException(status_code=403, detail="Account is not eligible")
        if channel is OtpChannel.EMAIL:
            if user.email_verified_at is None or not user.normalized_email:
                raise HTTPException(status_code=400, detail="Channel is not eligible")
            identity = user.normalized_email
            purpose = OtpPurpose.STEP_UP_EMAIL
        else:
            if user.phone_verified_at is None or not user.phone_number:
                raise HTTPException(status_code=400, detail="Channel is not eligible")
            identity = user.phone_number
            purpose = OtpPurpose.STEP_UP_PHONE
        await self._check_rate_limits(
            scope=f"step_up_request:{channel.value}",
            identity=str(user.id),
            client_ip=client_ip,
            request_id=request_id,
        )
        await self._check_cooldown(
            purpose,
            str(user.id),
            client_ip=client_ip,
            request_id=request_id,
        )
        challenge_id = secrets.token_urlsafe(24)
        code = f"{secrets.randbelow(10**OTP_LENGTH):0{OTP_LENGTH}d}"
        digest = self._otp_digest(challenge_id, user.id, code)
        expires_at = utc_now() + timedelta(seconds=self._settings.auth_otp_ttl_seconds)
        identity_digest = self._identity_digest(identity)
        slot = await self._active_challenges.supersede(
            identity_digest=identity_digest,
            channel=channel,
            purpose=purpose,
            challenge_id=challenge_id,
            user_id=user.id,
            otp_digest=digest,
            expires_at=expires_at,
            session_id=principal.session.id,
        )
        await self._outbox.cancel_pending(
            identity_digest=identity_digest,
            channel=channel,
            purpose=purpose,
            before_generation=slot.generation,
        )
        await self._outbox.create_delivery(
            challenge_id=challenge_id,
            generation=slot.generation,
            user_id=user.id,
            channel=channel,
            purpose=purpose,
            identity_digest=identity_digest,
            otp_digest=digest,
            encrypted_code=self._delivery_cipher.encrypt(
                kind="otp",
                challenge_id=challenge_id,
                channel=channel.value,
                purpose=purpose.value,
                value=code,
            ),
            request_id=request_id,
            ip_hash=self._ip_digest(client_ip),
            expires_at=expires_at,
            session_id=principal.session.id,
        )
        await self._audit_event(
            event_type=AuthAuditEventType.STEP_UP_REQUESTED,
            request_id=request_id,
            identity=str(user.id),
            client_ip=client_ip,
            user_id=user.id,
            outcome="accepted",
            channel=channel.value,
            reason_code="step_up_requested",
        )
        return challenge_id

    async def verify_step_up_otp(
        self,
        *,
        principal: AuthPrincipal,
        challenge_id: str,
        code: str,
        client_ip: str,
        request_id: str,
    ) -> AuthSessionDocument:
        user = principal.user
        if (
            principal.scope != "full"
            or user.status is not UserStatus.ACTIVE
            or user.deleted_at is not None
            or user.onboarding_status is not OnboardingStatus.COMPLETED
        ):
            raise HTTPException(status_code=403, detail="Account is not eligible")
        await self._check_rate_limits(
            scope="step_up_verify",
            identity=str(user.id),
            client_ip=client_ip,
            request_id=request_id,
        )
        challenge = await self._active_challenges.get_by_challenge_id(challenge_id)
        if (
            challenge is None
            or challenge.purpose
            not in {OtpPurpose.STEP_UP_EMAIL, OtpPurpose.STEP_UP_PHONE}
            or challenge.user_id != user.id
            or challenge.session_id != principal.session.id
        ):
            await self._audit_event(
                event_type=AuthAuditEventType.STEP_UP_FAILED,
                request_id=request_id,
                identity=str(user.id),
                client_ip=client_ip,
                user_id=user.id,
                outcome="failure",
                reason_code="step_up_challenge_mismatch",
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        current_identity = (
            user.normalized_email
            if challenge.channel is OtpChannel.EMAIL
            else user.phone_number or ""
        )
        if not current_identity or not compare_digest(
            challenge.identity_digest,
            self._identity_digest(current_identity),
        ):
            await self._audit_event(
                event_type=AuthAuditEventType.STEP_UP_FAILED,
                request_id=request_id,
                identity=str(user.id),
                client_ip=client_ip,
                user_id=user.id,
                outcome="failure",
                reason_code="step_up_identity_mismatch",
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        digest = self._otp_digest(challenge_id, user.id, code)
        consumed = await self._active_challenges.consume(
            challenge_id,
            generation=challenge.generation,
            otp_digest=digest,
            maximum_attempts=self._settings.auth_otp_max_attempts,
        )
        if consumed is None:
            await self._active_challenges.increment_attempt(
                challenge_id,
                generation=challenge.generation,
                maximum_attempts=self._settings.auth_otp_max_attempts,
            )
            await self._audit_event(
                event_type=AuthAuditEventType.STEP_UP_FAILED,
                request_id=request_id,
                identity=str(user.id),
                client_ip=client_ip,
                user_id=user.id,
                outcome="failure",
                channel=challenge.channel.value,
                reason_code="step_up_invalid_or_expired_otp",
            )
            raise HTTPException(status_code=400, detail="Invalid or expired code")
        updated_session = await self._sessions.record_reauthentication(
            principal.session.id,
            user_id=user.id,
        )
        if updated_session is None:
            await self._audit_event(
                event_type=AuthAuditEventType.STEP_UP_FAILED,
                request_id=request_id,
                identity=str(user.id),
                client_ip=client_ip,
                user_id=user.id,
                outcome="failure",
                channel=challenge.channel.value,
                reason_code="step_up_session_unavailable",
            )
            raise HTTPException(status_code=401, detail="Authentication required")
        await self._audit_event(
            event_type=AuthAuditEventType.STEP_UP_SUCCEEDED,
            request_id=request_id,
            identity=str(user.id),
            client_ip=client_ip,
            user_id=user.id,
            outcome="success",
            channel=challenge.channel.value,
            reason_code="step_up_verified",
        )
        return updated_session

    async def cancel_contact_change(
        self,
        *,
        principal: AuthPrincipal,
        operation_id: str,
        request_id: str,
        client_ip: str,
    ) -> None:
        self._require_recent_auth(principal)
        await self._active_challenges.invalidate_contact_change(
            principal.user.id,
            operation_id=operation_id,
        )
        await self._contact_changes.invalidate_for_user(
            principal.user.id,
            purpose=ContactChangePurpose.EMAIL,
            operation_id=operation_id,
        )
        await self._contact_changes.invalidate_for_user(
            principal.user.id,
            purpose=ContactChangePurpose.MOBILE,
            operation_id=operation_id,
        )
        await self._audit_event(
            event_type=AuthAuditEventType.CONTACT_CHANGE_CANCELLED,
            request_id=request_id,
            identity=str(principal.user.id),
            client_ip=client_ip,
            user_id=principal.user.id,
            outcome="success",
            reason_code="contact_change_cancelled",
        )

    async def list_sessions(
        self,
        user_id: MongoObjectId,
    ) -> list[AuthSessionDocument]:
        return await self._sessions.list_active_by_user(user_id)

    async def _revoke_with_notice(
        self,
        *,
        user_id: MongoObjectId,
        request_id: str,
        client_ip: str,
        event: Literal["session_revoked", "refresh_reuse", "logout_all"],
        session_id: MongoObjectId | None = None,
        except_session_id: MongoObjectId | None = None,
        reason: str = "session_revoked",
    ) -> int:
        # Stable across transaction callback retries. Only a winning update
        # can create an intent. No session identifier goes into the outbox.
        operation_id = SESSION_PREFIX + secrets.token_urlsafe(24)
        reuse = event == "refresh_reuse"

        async def apply(txn: AsyncClientSession) -> int:
            if event == "logout_all":
                count = await self._sessions.revoke_for_user(
                    user_id,
                    reason=event,
                    except_session_id=except_session_id,
                    session=txn,
                )
            else:
                if session_id is None:
                    raise ValueError("A target session is required")
                count = int(
                    await self._sessions.revoke(
                        session_id,
                        user_id=user_id,
                        reason=event if reuse else reason,
                        session=txn,
                    )
                )
            if not count:
                return 0
            await self._audit_event(
                event_type=(
                    AuthAuditEventType.REFRESH_REUSE_DETECTED
                    if reuse
                    else AuthAuditEventType.SESSION_REVOKED
                ),
                outcome="failure" if reuse else "success",
                request_id=request_id,
                identity=str(user_id),
                client_ip=client_ip,
                user_id=user_id,
                reason_code=(
                    "refresh_token_reuse"
                    if reuse
                    else "logout_all"
                    if event == "logout_all"
                    else reason
                ),
                session=txn,
            )
            user = await self._users.get(user_id, session=txn)
            if user is not None:
                await self._account_notice(
                    user=user, operation_id=operation_id, event=event, session=txn
                )
            return count

        try:
            async with self._database.client.start_session() as txn:
                return int(await txn.with_transaction(apply))
        except OperationFailure as exc:
            if exc.code == 20:
                raise HTTPException(503, "Session revocation is unavailable") from None
            raise

    async def revoke_session_for_user(
        self,
        session_id: MongoObjectId,
        *,
        user_id: MongoObjectId,
        request_id: str,
        client_ip: str,
        reason: str = "session_revoked",
    ) -> bool:
        return bool(
            await self._revoke_with_notice(
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
                client_ip=client_ip,
                event="session_revoked",
                reason=reason,
            )
        )

    async def revoke_all_sessions(
        self,
        user_id: MongoObjectId,
        *,
        except_session_id: MongoObjectId | None = None,
        request_id: str,
        client_ip: str,
    ) -> int:
        return await self._revoke_with_notice(
            user_id=user_id,
            request_id=request_id,
            client_ip=client_ip,
            event="logout_all",
            except_session_id=except_session_id,
        )


def decode_bearer_header(
    authorization: str | None,
) -> str:
    if authorization is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.casefold() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    return token
