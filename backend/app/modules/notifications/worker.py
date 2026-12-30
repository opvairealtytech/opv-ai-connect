import re
from datetime import timedelta

from app.db.base import utc_now
from app.integrations.delivery import (
    DeliveryOutcome,
    can_send,
    submit_with_reference,
)
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.audit_repository import AuthAuditRepository
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.auth.sms_guard import QuotaBlocked, SmsDeliveryGuard, StaleReservation
from app.modules.notifications.email_templates import (
    ACCOUNT_NOTICES,
    TransactionalEmail,
    decode_email_payload,
    security_notification_email,
)
from app.modules.notifications.models import (
    NotificationChannel,
    NotificationStatus,
    notification_binding,
)
from app.modules.notifications.providers import NotificationProvider
from app.modules.notifications.repository import (
    MAX_DELIVERY_ATTEMPTS,
    NotificationRepository,
)


class NotificationWorker:
    def __init__(
        self,
        repository: NotificationRepository,
        cipher: OtpDeliveryCipher,
        provider: NotificationProvider,
        contact_changes: ContactChangeRepository,
        audit: AuthAuditRepository | None = None,
        sms_guard: SmsDeliveryGuard | None = None,
        *,
        email_only: bool = False,
        support_email: str | None = None,
    ) -> None:
        self._repository = repository
        self._cipher = cipher
        self._provider = provider
        self._contact_changes = contact_changes
        self._audit = audit
        self._sms_guard = sms_guard
        self._email_only = email_only
        self._support_email = support_email

    async def process_once(self, *, notification_id: str | None = None) -> bool:
        if notification_id is not None and not self._email_only:
            return False
        if self._email_only or notification_id is not None:
            notification = await self._repository.claim_next(
                channel=NotificationChannel.EMAIL,
                notification_id=notification_id,
            )
        else:
            notification = await self._repository.claim_next()
        if notification is None:
            return False
        sms = notification.channel is NotificationChannel.SMS
        if notification.attempts >= MAX_DELIVERY_ATTEMPTS or (
            sms
            and (
                notification.available_at >= notification.expires_at
                or self._sms_guard is None
            )
        ):
            return await self._repository.finish(
                notification, status=NotificationStatus.FAILED
            )
        binding = notification_binding(
            notification.contact_change_id, notification.user_id
        )
        if not binding and not await self._contact_changes.is_completed(
            operation_id=notification.contact_change_id,
            user_id=notification.user_id,
        ):
            await self._repository.defer(
                notification,
                available_at=utc_now() + timedelta(seconds=30),
            )
            return True
        try:
            if binding and sms:
                raise ValueError("Session notices require email")
            recipient = self._cipher.decrypt(
                notification.encrypted_recipient,
                kind="identity",
                challenge_id=notification.notification_id,
                channel=notification.channel.value,
                purpose="security_notification_recipient" + binding,
            )
            message = self._cipher.decrypt(
                notification.encrypted_message,
                kind="identity",
                challenge_id=notification.notification_id,
                channel=notification.channel.value,
                purpose="security_notification_message" + binding,
            )
            email: TransactionalEmail | None = None
            if notification.channel is NotificationChannel.EMAIL:
                account = decode_email_payload(
                    message,
                    event="account_security",
                    metadata_keys=frozenset({"event_type"}),
                )
                if account is not None:
                    email, metadata = account
                    event = metadata["event_type"]
                    if event not in ACCOUNT_NOTICES or bool(binding) != (
                        event != "mobile_changed"
                    ):
                        raise ValueError("Invalid security event binding")
                    message = email.text
                elif binding:
                    raise ValueError("Invalid session security payload")
                elif message.lstrip().startswith("{"):
                    decoded = decode_email_payload(
                        message,
                        event="contact_change",
                        metadata_keys=frozenset({"recipient_role"}),
                    )
                    if decoded is None or decoded[1]["recipient_role"] not in (
                        "old",
                        "new",
                    ):
                        raise ValueError("Invalid contact-change email payload")
                    email = decoded[0]
                    message = email.text
                else:
                    email = security_notification_email(
                        message=message,
                        support_email=self._support_email,
                    )
        except Exception:
            if self._audit is not None:
                await self._audit.append(
                    event_type=AuthAuditEventType.NOTIFICATION_FAILED,
                    outcome="failure",
                    request_id=notification.notification_id,
                    reason_code="notification_payload_invalid",
                )
            return await self._repository.finish(
                notification,
                status=NotificationStatus.FAILED,
            )
        if sms and self._sms_guard is not None:
            try:
                await self._sms_guard.reserve(
                    phone_number=recipient,
                    user_id=notification.user_id,
                    notification=True,
                    authorize=lambda session: self._repository.reserve_attempt(
                        notification, session=session
                    ),
                )
            except StaleReservation:
                return True
            except QuotaBlocked as blocked:
                reason = blocked.reason
                if reason == "sms_country_blocked":
                    await self._repository.finish(
                        notification,
                        status=NotificationStatus.FAILED,
                    )
                else:
                    await self._repository.defer(
                        notification,
                        available_at=blocked.reset_at,
                    )
                if self._audit is not None:
                    await self._audit.append(
                        event_type=AuthAuditEventType.NOTIFICATION_FAILED,
                        outcome="failure",
                        request_id=notification.notification_id,
                        reason_code=reason or "sms_delivery_blocked",
                    )
                return True
        elif not await self._repository.reserve_attempt(notification):
            return True
        if not can_send(notification.lease_until, notification.expires_at):
            return True
        outcome, provider_reference = await submit_with_reference(
            self._provider.send(
                notification.channel.value,
                recipient,
                message,
                idempotency_key=notification.notification_id,
                email=email if not sms else None,
                logical_created_at=notification.created_at,
                expires_at=notification.expires_at,
            ),
            sms=sms,
        )
        if outcome is not DeliveryOutcome.ACCEPTED:
            if outcome is DeliveryOutcome.RETRYABLE:
                await self._repository.retry(
                    notification,
                    available_at=utc_now() + timedelta(seconds=30),
                )
            else:
                await self._repository.finish(
                    notification, status=NotificationStatus.FAILED
                )
            if self._audit is not None:
                await self._audit.append(
                    event_type=AuthAuditEventType.NOTIFICATION_FAILED,
                    outcome="failure",
                    request_id=notification.notification_id,
                    reason_code="notification_provider_failed",
                )
            return True
        finished = await self._repository.finish(
            notification,
            status=NotificationStatus.SENT,
            provider_reference=(
                str(provider_reference) if provider_reference is not None else None
            ),
        )
        if finished and self._audit is not None:
            await self._audit.append(
                event_type=AuthAuditEventType.NOTIFICATION_SENT,
                outcome="success",
                request_id=notification.notification_id,
                reason_code="notification_delivered",
            )
        return True

    async def process_resend_once(self, notification_id: str) -> bool:
        if (
            not self._email_only
            or re.fullmatch(r"[A-Za-z0-9_-]{32,64}", notification_id) is None
        ):
            return False
        return await self.process_once(notification_id=notification_id)
