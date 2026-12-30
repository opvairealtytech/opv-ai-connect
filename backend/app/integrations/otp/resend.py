"""Deterministic OTP emails rendered only from a validated challenge."""

import re
from datetime import timedelta
from uuid import UUID

from app.db.base import utc_now
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome
from app.integrations.otp.providers import EmailOtpContext
from app.integrations.resend import ResendTransport
from app.modules.notifications.email_layout import OTP_COPY, otp_email


class ResendEmailOtpProvider:
    def __init__(
        self, transport: ResendTransport, *, support_email: str | None = None
    ) -> None:
        self._transport = transport
        self._support_email = support_email

    async def send(
        self,
        destination: str,
        code: str,
        *,
        idempotency_key: str,
        context: EmailOtpContext | None = None,
    ) -> UUID:
        if (
            context is None
            or context.purpose not in OTP_COPY
            or not re.fullmatch(r"[0-9]{6}", code)
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,64}", idempotency_key)
            or context.created_at.utcoffset() is None
            or context.expires_at.utcoffset() is None
            or not context.created_at <= utc_now() < context.expires_at
            or context.expires_at >= context.created_at + timedelta(hours=24)
        ):
            raise DeliveryFailure(DeliveryOutcome.PERMANENT)
        # The outbox deadline is immutable, unlike a relative countdown.
        email = otp_email(
            purpose=context.purpose,
            code=code,
            expires_at=context.expires_at,
            support_email=self._support_email,
        )
        return await self._transport.send(
            recipient=destination,
            subject=email.subject,
            text=email.text,
            html=email.html,
            logical_id="opv/email-otp/" + idempotency_key,
            expires_at=context.expires_at,
        )
