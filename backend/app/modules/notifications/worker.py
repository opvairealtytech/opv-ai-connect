import asyncio
from datetime import timedelta

from app.db.base import utc_now
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.audit_repository import AuthAuditRepository
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.auth.sms_guard import SmsDeliveryGuard
from app.modules.notifications.models import NotificationChannel, NotificationStatus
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
    ) -> None:
        self._repository = repository
        self._cipher = cipher
        self._provider = provider
        self._contact_changes = contact_changes
        self._audit = audit
        self._sms_guard = sms_guard

    async def process_once(self) -> bool:
        notification = await self._repository.claim_next()
        if notification is None:
            return False
        if notification.attempts >= MAX_DELIVERY_ATTEMPTS:
            return await self._repository.finish(
                notification, status=NotificationStatus.FAILED
            )
        if not await self._contact_changes.is_completed(
            operation_id=notification.contact_change_id,
            user_id=notification.user_id,
        ):
            await self._repository.defer(
                notification,
                available_at=utc_now() + timedelta(seconds=30),
            )
            return True
        try:
            recipient = self._cipher.decrypt(
                notification.encrypted_recipient,
                kind="identity",
                challenge_id=notification.notification_id,
                channel=notification.channel.value,
                purpose="security_notification_recipient",
            )
            message = self._cipher.decrypt(
                notification.encrypted_message,
                kind="identity",
                challenge_id=notification.notification_id,
                channel=notification.channel.value,
                purpose="security_notification_message",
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
        if (
            notification.channel is NotificationChannel.SMS
            and self._sms_guard is not None
        ):
            allowed, reason = await self._sms_guard.consume_quota(
                phone_number=recipient,
                user_id=notification.user_id,
            )
            if not allowed:
                if reason == "sms_country_blocked":
                    await self._repository.finish(
                        notification,
                        status=NotificationStatus.FAILED,
                    )
                else:
                    await self._repository.defer(
                        notification,
                        available_at=utc_now() + timedelta(seconds=60),
                    )
                if self._audit is not None:
                    await self._audit.append(
                        event_type=AuthAuditEventType.NOTIFICATION_FAILED,
                        outcome="failure",
                        request_id=notification.notification_id,
                        reason_code=reason or "sms_delivery_blocked",
                    )
                return True
        if not await self._repository.reserve_attempt(notification):
            return True
        try:
            async with asyncio.timeout(30):
                await self._provider.send(
                    notification.channel.value,
                    recipient,
                    message,
                    idempotency_key=notification.notification_id,
                )
        except Exception:
            await self._repository.retry(
                notification,
                available_at=utc_now() + timedelta(seconds=30),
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
        )
        if finished and self._audit is not None:
            await self._audit.append(
                event_type=AuthAuditEventType.NOTIFICATION_SENT,
                outcome="success",
                request_id=notification.notification_id,
                reason_code="notification_delivered",
            )
        return True
