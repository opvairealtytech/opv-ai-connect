import asyncio
import logging
import re
import secrets
from datetime import timedelta
from hmac import compare_digest

from pymongo.errors import PyMongoError

from app.core.config import AuthWorkerSettings, Settings
from app.db.base import MongoObjectId, utc_now
from app.db.exceptions import DuplicateRecordError
from app.db.repository import Database
from app.integrations.delivery import (
    DeliveryOutcome,
    can_send,
    submit_with_reference,
)
from app.integrations.otp.providers import (
    EmailOtpContext,
    EmailOtpProvider,
    SmsOtpProvider,
)
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.audit_repository import AuthAuditRepository
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.delivery_crypto import InvalidDeliveryPayload, OtpDeliveryCipher
from app.modules.auth.delivery_outbox import AuthOtpDeliveryOutboxRepository
from app.modules.auth.models import (
    AuthOtpDeliveryDocument,
    ContactChangePurpose,
    OtpChannel,
    OtpDeliveryErrorCode,
    OtpDeliveryStage,
    OtpDeliveryStatus,
    OtpPurpose,
)
from app.modules.auth.otp_repository import ActiveOtpChallengeRepository
from app.modules.auth.privacy import hmac_sha256
from app.modules.auth.schemas import RegistrationEmailOtpRequest
from app.modules.auth.sms_guard import QuotaBlocked, SmsDeliveryGuard, StaleReservation
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from app.modules.users.repository import InvalidStoredIdentity, UserRepository

LEASE_SECONDS = 60
MAX_RETRY_SECONDS = 60


class AuthOtpDeliveryWorker:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        email_provider: EmailOtpProvider | None,
        sms_provider: SmsOtpProvider | None,
        logger: logging.Logger,
        sms_guard: SmsDeliveryGuard | None = None,
    ) -> None:
        if settings.auth_delivery_encryption_key is None:
            raise ValueError("Authentication delivery encryption key is required")
        self._settings = settings
        self._cipher = OtpDeliveryCipher(settings.auth_delivery_encryption_key)
        self._email_provider = email_provider
        self._sms_provider = sms_provider
        self._logger = logger
        self._outbox = AuthOtpDeliveryOutboxRepository(database)
        self._challenges = ActiveOtpChallengeRepository(database)
        self._contact_changes = ContactChangeRepository(database)
        self._users = UserRepository(database)
        self._audit = AuthAuditRepository(database)
        self._sms_guard = (
            sms_guard
            if sms_guard is not None
            else (
                SmsDeliveryGuard(database, settings)
                if settings.auth_otp_secret is not None
                else None
            )
        )

    def _identity_digest(self, identity: str) -> str:
        secret = self._settings.auth_otp_secret
        if secret is None:
            raise ValueError("Authentication OTP secret is required")
        return hmac_sha256(
            secret.get_secret_value(),
            "auth_identity",
            identity,
        )

    def _otp_digest(
        self,
        challenge_id: str,
        user_id: MongoObjectId,
        code: str,
    ) -> str:
        secret = self._settings.auth_otp_secret
        if secret is None:
            raise ValueError("Authentication OTP secret is required")
        return hmac_sha256(
            secret.get_secret_value(),
            "auth_otp",
            f"{challenge_id}:{user_id}:{code}",
        )

    def _identity_for_user(
        self,
        user: UserDocument,
        channel: OtpChannel,
    ) -> str | None:
        if channel is OtpChannel.EMAIL:
            return user.normalized_email
        return user.phone_number

    def _eligible(
        self,
        user: UserDocument | None,
        *,
        channel: OtpChannel,
        purpose: OtpPurpose,
        identity_digest: str,
    ) -> tuple[UserDocument, str] | None:
        if user is None or user.deleted_at is not None:
            return None
        if purpose in {
            OtpPurpose.REGISTRATION_EMAIL,
            OtpPurpose.REGISTRATION_PHONE,
        }:
            if user.status is not UserStatus.PENDING:
                return None
        elif user.status is not UserStatus.ACTIVE:
            return None
        identity = self._identity_for_user(user, channel)
        if identity is None or not compare_digest(
            identity_digest,
            self._identity_digest(identity),
        ):
            return None

        if purpose is OtpPurpose.REGISTRATION_EMAIL:
            valid = (
                channel is OtpChannel.EMAIL
                and user.onboarding_status
                is OnboardingStatus.PENDING_EMAIL_VERIFICATION
                and user.email_verified_at is None
            )
        elif purpose is OtpPurpose.REGISTRATION_PHONE:
            valid = (
                channel is OtpChannel.PHONE
                and user.onboarding_status
                is OnboardingStatus.PENDING_PHONE_VERIFICATION
                and user.email_verified_at is not None
                and user.phone_verified_at is None
            )
        elif purpose is OtpPurpose.LOGIN_EMAIL:
            valid = (
                channel is OtpChannel.EMAIL
                and user.onboarding_status is OnboardingStatus.COMPLETED
                and user.email_verified_at is not None
            )
        elif purpose is OtpPurpose.LOGIN_PHONE:
            valid = (
                channel is OtpChannel.PHONE
                and user.onboarding_status is OnboardingStatus.COMPLETED
                and user.email_verified_at is not None
                and user.phone_verified_at is not None
            )
        elif purpose is OtpPurpose.STEP_UP_EMAIL:
            valid = (
                channel is OtpChannel.EMAIL
                and user.onboarding_status is OnboardingStatus.COMPLETED
                and user.email_verified_at is not None
            )
        elif purpose is OtpPurpose.STEP_UP_PHONE:
            valid = (
                channel is OtpChannel.PHONE
                and user.onboarding_status is OnboardingStatus.COMPLETED
                and user.email_verified_at is not None
                and user.phone_verified_at is not None
            )
        elif purpose in {
            OtpPurpose.CONTACT_EXISTING_EMAIL,
            OtpPurpose.CONTACT_NEW_EMAIL,
        }:
            valid = (
                channel is OtpChannel.EMAIL
                and user.status is UserStatus.ACTIVE
                and user.onboarding_status is OnboardingStatus.COMPLETED
                and user.email_verified_at is not None
            )
        elif purpose in {
            OtpPurpose.CONTACT_EXISTING_MOBILE,
            OtpPurpose.CONTACT_NEW_MOBILE,
        }:
            valid = (
                channel is OtpChannel.PHONE
                and user.status is UserStatus.ACTIVE
                and user.onboarding_status is OnboardingStatus.COMPLETED
                and user.phone_verified_at is not None
            )
        else:
            valid = False
        return (user, identity) if valid else None

    async def process_once(self) -> bool:
        if self._settings.auth_sms_provider in (
            "2factor_live",
            "2factor_custom_live",
        ):
            raise ValueError("Live 2Factor requires an explicitly selected challenge")
        if self._settings.auth_email_provider == "resend":
            delivery = await self._outbox.claim_next(
                lease_seconds=LEASE_SECONDS,
                email_only=True,
            )
        else:
            delivery = await self._outbox.claim_next(lease_seconds=LEASE_SECONDS)
        return await self._process_claim(delivery)

    async def process_resend_once(self, challenge_id: str) -> bool:
        """Claim only the selected email. Resolution may precede one submission."""
        if not isinstance(self._settings, AuthWorkerSettings) or (
            self._settings.auth_email_provider != "resend"
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,64}", challenge_id)
        ):
            raise ValueError("Invalid Resend pilot selection")
        target = (
            challenge_id,
            tuple(
                self._identity_digest(address)
                for address in self._settings.resend_allowed_recipients
            ),
        )
        delivery = await self._outbox.claim_next(
            lease_seconds=LEASE_SECONDS, email_target=target
        )
        if delivery is not None and delivery.stage is OtpDeliveryStage.RESOLUTION:
            await self._process_claim(delivery)
            delivery = await self._outbox.claim_next(
                lease_seconds=LEASE_SECONDS, email_target=target
            )
        return await self._process_claim(delivery)

    async def process_twofactor_once(self, challenge_id: str) -> bool:
        """Claim only the selected SMS challenge for the exact worker allowlist."""
        if not isinstance(self._settings, AuthWorkerSettings) or (
            self._settings.auth_sms_provider
            not in ("2factor_live", "2factor_custom_live")
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,64}", challenge_id)
        ):
            raise ValueError("Invalid live 2Factor pilot selection")
        target = (
            challenge_id,
            tuple(
                self._identity_digest(number)
                for number in self._settings.twofactor_allowed_numbers
            ),
        )
        delivery = await self._outbox.claim_next(
            lease_seconds=LEASE_SECONDS, sms_target=target
        )
        if delivery is not None and delivery.stage is OtpDeliveryStage.RESOLUTION:
            await self._process_claim(delivery)
            delivery = await self._outbox.claim_next(
                lease_seconds=LEASE_SECONDS, sms_target=target
            )
        return await self._process_claim(delivery)

    async def _process_claim(self, delivery: AuthOtpDeliveryDocument | None) -> bool:
        if delivery is None:
            return False
        if delivery.stage is OtpDeliveryStage.RESOLUTION:
            try:
                await self._resolve_request(delivery)
            except InvalidStoredIdentity:
                await self._outbox.finish(delivery, status=OtpDeliveryStatus.SUPPRESSED)
        else:
            await self._deliver(delivery)
        return True

    async def _resolve_request(
        self,
        delivery: AuthOtpDeliveryDocument,
    ) -> None:
        if not await self._is_current_generation(delivery):
            await self._outbox.finish(
                delivery,
                status=OtpDeliveryStatus.SUPPRESSED,
            )
            return
        if delivery.encrypted_identity is None:
            await self._terminal_failure(
                delivery,
                OtpDeliveryErrorCode.PAYLOAD_INVALID,
            )
            return
        try:
            identity = self._cipher.decrypt(
                delivery.encrypted_identity,
                kind="identity",
                challenge_id=delivery.challenge_id,
                channel=delivery.channel.value,
                purpose=delivery.purpose.value,
            )
        except InvalidDeliveryPayload:
            await self._terminal_failure(
                delivery,
                OtpDeliveryErrorCode.PAYLOAD_INVALID,
            )
            return
        if not compare_digest(
            delivery.identity_digest,
            self._identity_digest(identity),
        ):
            await self._terminal_failure(
                delivery,
                OtpDeliveryErrorCode.PAYLOAD_INVALID,
            )
            return

        if delivery.purpose is OtpPurpose.REGISTRATION_EMAIL:
            if delivery.encrypted_registration is None:
                await self._terminal_failure(
                    delivery,
                    OtpDeliveryErrorCode.PAYLOAD_INVALID,
                )
                return
            try:
                registration_json = self._cipher.decrypt(
                    delivery.encrypted_registration,
                    kind="registration",
                    challenge_id=delivery.challenge_id,
                    channel=delivery.channel.value,
                    purpose=delivery.purpose.value,
                )
                registration = RegistrationEmailOtpRequest.model_validate_json(
                    registration_json
                )
            except (InvalidDeliveryPayload, ValueError):
                await self._terminal_failure(
                    delivery,
                    OtpDeliveryErrorCode.PAYLOAD_INVALID,
                )
                return
            user = await self._users.get_by_email(identity)
            if user is None:
                try:
                    user = await self._users.create_pending_registration(
                        registration,
                        terms_version=self._settings.auth_terms_version,
                    )
                except DuplicateRecordError:
                    user = await self._users.get_by_email(identity)
        else:
            user = (
                await self._users.get_by_email(identity)
                if delivery.channel is OtpChannel.EMAIL
                else await self._users.get_by_phone(identity)
            )
        eligible = self._eligible(
            user,
            channel=delivery.channel,
            purpose=delivery.purpose,
            identity_digest=delivery.identity_digest,
        )
        if eligible is None:
            await self._outbox.finish(
                delivery,
                status=OtpDeliveryStatus.SUPPRESSED,
            )
            return

        user, _destination = eligible
        code = f"{secrets.randbelow(10**6):06d}"
        otp_digest = self._otp_digest(delivery.challenge_id, user.id, code)
        encrypted_code = self._cipher.encrypt(
            kind="otp",
            challenge_id=delivery.challenge_id,
            channel=delivery.channel.value,
            purpose=delivery.purpose.value,
            value=code,
        )
        await self._outbox.promote_to_delivery(
            delivery,
            user_id=user.id,
            otp_digest=otp_digest,
            encrypted_code=encrypted_code,
        )

    async def _ensure_challenge(
        self,
        delivery: AuthOtpDeliveryDocument,
    ) -> bool:
        if (
            delivery.generation is None
            or delivery.user_id is None
            or delivery.otp_digest is None
        ):
            return False
        challenge = await self._challenges.get_by_challenge_id(delivery.challenge_id)
        if (
            challenge is not None
            and challenge.generation == delivery.generation
            and challenge.identity_digest == delivery.identity_digest
            and challenge.channel is delivery.channel
            and challenge.purpose is delivery.purpose
            and challenge.otp_digest in (None, delivery.otp_digest)
            and challenge.consumed_at is None
            and challenge.invalidated_at is None
        ):
            if challenge.otp_digest is None:
                await self._challenges.activate(
                    challenge_id=delivery.challenge_id,
                    generation=delivery.generation,
                    user_id=delivery.user_id,
                    otp_digest=delivery.otp_digest,
                )
                challenge = await self._challenges.get_by_challenge_id(
                    delivery.challenge_id
                )
        return (
            challenge is not None
            and challenge.user_id == delivery.user_id
            and challenge.channel is delivery.channel
            and challenge.purpose is delivery.purpose
            and challenge.identity_digest == delivery.identity_digest
            and challenge.generation == delivery.generation
            and challenge.otp_digest == delivery.otp_digest
            and challenge.consumed_at is None
            and challenge.invalidated_at is None
            and challenge.expires_at > utc_now()
        )

    async def _is_current_generation(
        self,
        delivery: AuthOtpDeliveryDocument,
    ) -> bool:
        if delivery.generation is None:
            return False
        challenge = await self._challenges.get_by_challenge_id(delivery.challenge_id)
        return (
            challenge is not None
            and challenge.generation == delivery.generation
            and challenge.identity_digest == delivery.identity_digest
            and challenge.channel is delivery.channel
            and challenge.purpose is delivery.purpose
            and challenge.consumed_at is None
            and challenge.invalidated_at is None
            and challenge.expires_at > utc_now()
        )

    def _provider(
        self, channel: OtpChannel
    ) -> EmailOtpProvider | SmsOtpProvider | None:
        return (
            self._email_provider if channel is OtpChannel.EMAIL else self._sms_provider
        )

    async def _deliver(self, delivery: AuthOtpDeliveryDocument) -> None:
        sms = delivery.channel is OtpChannel.PHONE
        if sms and delivery.available_at >= delivery.expires_at:
            await self._terminal_failure(
                delivery, OtpDeliveryErrorCode.PROVIDER_UNAVAILABLE
            )
            return
        if (
            delivery.user_id is None
            or delivery.otp_digest is None
            or delivery.encrypted_code is None
        ):
            await self._terminal_failure(
                delivery,
                OtpDeliveryErrorCode.PAYLOAD_INVALID,
            )
            return
        user = await self._users.get(delivery.user_id)
        contact_purpose = delivery.purpose in {
            OtpPurpose.CONTACT_EXISTING_EMAIL,
            OtpPurpose.CONTACT_NEW_EMAIL,
            OtpPurpose.CONTACT_EXISTING_MOBILE,
            OtpPurpose.CONTACT_NEW_MOBILE,
        }
        if contact_purpose:
            if delivery.contact_change_id is None or delivery.contact_stage is None:
                await self._outbox.finish(
                    delivery,
                    status=OtpDeliveryStatus.SUPPRESSED,
                )
                return
            if (
                delivery.contact_change_id is not None
                and delivery.purpose
                in {
                    OtpPurpose.CONTACT_NEW_EMAIL,
                    OtpPurpose.CONTACT_NEW_MOBILE,
                }
                and not await self._contact_changes.existing_verified(
                    operation_id=delivery.contact_change_id,
                    user_id=delivery.user_id,
                    purpose=(
                        ContactChangePurpose.EMAIL
                        if delivery.purpose
                        in {
                            OtpPurpose.CONTACT_EXISTING_EMAIL,
                            OtpPurpose.CONTACT_NEW_EMAIL,
                        }
                        else ContactChangePurpose.MOBILE
                    ),
                )
            ):
                await self._outbox.finish(
                    delivery,
                    status=OtpDeliveryStatus.SUPPRESSED,
                )
                return
            if (
                user is None
                or user.status is not UserStatus.ACTIVE
                or user.deleted_at is not None
            ):
                eligible = None
            elif delivery.purpose in {
                OtpPurpose.CONTACT_NEW_EMAIL,
                OtpPurpose.CONTACT_NEW_MOBILE,
            }:
                eligible = (user, "")
            elif delivery.purpose is OtpPurpose.CONTACT_EXISTING_EMAIL:
                eligible = (
                    (user, user.normalized_email) if user.normalized_email else None
                )
            else:
                eligible = (user, user.phone_number) if user.phone_number else None
        else:
            eligible = self._eligible(
                user,
                channel=delivery.channel,
                purpose=delivery.purpose,
                identity_digest=delivery.identity_digest,
            )
        if eligible is None:
            finished = await self._outbox.finish(
                delivery,
                status=OtpDeliveryStatus.SUPPRESSED,
            )
            if finished and delivery.generation is not None:
                await self._challenges.invalidate(
                    delivery.challenge_id,
                    generation=delivery.generation,
                )
            return
        user, destination = eligible
        if contact_purpose and delivery.purpose in {
            OtpPurpose.CONTACT_NEW_EMAIL,
            OtpPurpose.CONTACT_NEW_MOBILE,
        }:
            if delivery.encrypted_identity is None:
                await self._terminal_failure(
                    delivery,
                    OtpDeliveryErrorCode.PAYLOAD_INVALID,
                )
                return
            try:
                destination = self._cipher.decrypt(
                    delivery.encrypted_identity,
                    kind="identity",
                    challenge_id=delivery.challenge_id,
                    channel=delivery.channel.value,
                    purpose=delivery.purpose.value,
                )
            except InvalidDeliveryPayload:
                await self._terminal_failure(
                    delivery,
                    OtpDeliveryErrorCode.PAYLOAD_INVALID,
                )
                return
        if not await self._ensure_challenge(delivery):
            await self._terminal_failure(
                delivery,
                OtpDeliveryErrorCode.PAYLOAD_INVALID,
            )
            return
        try:
            code = self._cipher.decrypt(
                delivery.encrypted_code,
                kind="otp",
                challenge_id=delivery.challenge_id,
                channel=delivery.channel.value,
                purpose=delivery.purpose.value,
            )
        except InvalidDeliveryPayload:
            await self._terminal_failure(
                delivery,
                OtpDeliveryErrorCode.PAYLOAD_INVALID,
            )
            return
        attempt = await self._outbox.begin_delivery_attempt(
            delivery,
            maximum_attempts=self._settings.auth_delivery_max_attempts,
        )
        if attempt is None:
            if delivery.delivery_attempts >= self._settings.auth_delivery_max_attempts:
                await self._terminal_failure(
                    delivery,
                    OtpDeliveryErrorCode.ATTEMPTS_EXHAUSTED,
                )
            return
        if not await self._is_current_generation(delivery):
            await self._outbox.finish(
                attempt,
                status=OtpDeliveryStatus.SUPPRESSED,
            )
            return
        provider = self._provider(delivery.channel)
        if provider is None:
            await self._terminal_failure(
                attempt,
                OtpDeliveryErrorCode.PROVIDER_NOT_CONFIGURED,
            )
            return
        if sms:
            if self._sms_guard is None:
                await self._terminal_failure(
                    attempt, OtpDeliveryErrorCode.PROVIDER_NOT_CONFIGURED
                )
                return
            try:
                await self._sms_guard.reserve(
                    phone_number=destination,
                    user_id=delivery.user_id,
                    authorize=lambda session: self._outbox.authorize_send(
                        attempt, session=session
                    ),
                )
            except StaleReservation:
                return
            except QuotaBlocked as blocked:
                reason = blocked.reason
                finished = await self._outbox.finish(
                    attempt,
                    status=OtpDeliveryStatus.SUPPRESSED,
                )
                if finished and delivery.generation is not None:
                    await self._challenges.invalidate(
                        delivery.challenge_id,
                        generation=delivery.generation,
                    )
                if finished:
                    await self._audit.append(
                        event_type=AuthAuditEventType.VERIFICATION_FAILED,
                        outcome="failure",
                        request_id=delivery.request_id,
                        normalized_email_hash=delivery.identity_digest,
                        ip_hash=delivery.ip_hash,
                        actor_user_id=delivery.user_id,
                        reason_code=reason or "sms_delivery_blocked",
                    )
                return
        elif not await self._outbox.authorize_send(attempt):
            return
        if sms and not await self._is_current_generation(attempt):
            await self._outbox.finish(attempt, status=OtpDeliveryStatus.SUPPRESSED)
            return
        if not can_send(attempt.lease_until, attempt.expires_at):
            return
        if not sms and self._email_provider is not None:
            send = self._email_provider.send(
                destination,
                code,
                idempotency_key=attempt.challenge_id,
                context=EmailOtpContext(
                    attempt.purpose, attempt.created_at, attempt.expires_at
                ),
            )
        else:
            send = provider.send(
                destination, code, idempotency_key=attempt.challenge_id
            )
        outcome, provider_reference = await submit_with_reference(send, sms=sms)
        resend = not sms and self._settings.auth_email_provider == "resend"
        live_twofactor = sms and self._settings.auth_sms_provider in (
            "2factor_live",
            "2factor_custom_live",
        )
        if outcome is not DeliveryOutcome.ACCEPTED:
            self._logger.warning(
                "Authentication OTP delivery failed: %s", outcome.value
            )
            # Only Resend OTPs replay uncertain requests under the same bounded key.
            if live_twofactor or (
                outcome is not DeliveryOutcome.RETRYABLE
                and not (resend and outcome is DeliveryOutcome.AMBIGUOUS)
            ):
                await self._terminal_failure(
                    attempt,
                    OtpDeliveryErrorCode.PROVIDER_NOT_CONFIGURED
                    if outcome is DeliveryOutcome.CONFIGURATION
                    else OtpDeliveryErrorCode.PROVIDER_UNAVAILABLE,
                )
                return
            if (
                attempt.delivery_attempts >= self._settings.auth_delivery_max_attempts
                or utc_now() >= attempt.expires_at
            ):
                await self._terminal_failure(
                    attempt,
                    OtpDeliveryErrorCode.ATTEMPTS_EXHAUSTED,
                )
                return
            backoff = min(
                2 ** (attempt.delivery_attempts - 1) * 5,
                MAX_RETRY_SECONDS,
            )
            retry_at = utc_now() + timedelta(seconds=backoff)
            if resend and retry_at >= attempt.expires_at:
                await self._terminal_failure(
                    attempt, OtpDeliveryErrorCode.ATTEMPTS_EXHAUSTED
                )
                return
            await self._outbox.retry(
                attempt,
                available_at=retry_at,
                error_code=OtpDeliveryErrorCode.PROVIDER_UNAVAILABLE,
            )
            return
        await self._outbox.finish(
            attempt,
            status=OtpDeliveryStatus.SENT,
            accepted_only=resend
            or (
                sms
                and self._settings.auth_sms_provider
                in ("2factor", "2factor_live", "2factor_custom_live")
            ),
            provider_reference=(
                str(provider_reference)
                if resend and provider_reference is not None
                else None
            ),
        )

    async def _terminal_failure(
        self,
        delivery: AuthOtpDeliveryDocument,
        error_code: OtpDeliveryErrorCode,
    ) -> None:
        finished = await self._outbox.finish(
            delivery,
            status=OtpDeliveryStatus.FAILED,
            error_code=error_code,
        )
        if not finished:
            return
        if delivery.generation is not None:
            await self._challenges.invalidate(
                delivery.challenge_id,
                generation=delivery.generation,
            )
        await self._audit.append(
            event_type=AuthAuditEventType.VERIFICATION_FAILED,
            outcome="failure",
            request_id=delivery.request_id,
            normalized_email_hash=delivery.identity_digest,
            ip_hash=delivery.ip_hash,
            actor_user_id=delivery.user_id,
            reason_code=error_code.value,
        )

    async def run_forever(self) -> None:
        while True:
            try:
                processed = await self.process_once()
            except PyMongoError:
                self._logger.warning("Authentication delivery worker database error.")
                processed = False
            if not processed:
                await asyncio.sleep(self._settings.auth_delivery_poll_interval_seconds)
