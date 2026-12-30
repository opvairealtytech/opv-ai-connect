"""Atomic SMS delivery quota, circuit breaker, and destination country guard."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime

import phonenumbers
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core.config import Settings
from app.db.base import MongoObjectId, utc_now
from app.db.repository import Database
from app.modules.auth.privacy import hmac_sha256
from app.modules.auth.rate_limit_repository import AuthRateLimitRepository

HOUR_SECONDS = 3600
DAY_SECONDS = 86400


class StaleReservation(Exception):
    """Abort all counter changes if the delivery lease no longer permits I/O."""


class QuotaBlocked(Exception):
    def __init__(self, reason: str, reset_at: datetime) -> None:
        self.reason = reason
        self.reset_at = reset_at


class SmsDeliveryGuard:
    """Enforces country allowlists, per-destination/account quotas, and global caps.

    Uses the existing TTL-indexed ``auth_rate_limits`` collection with keyed
    HMAC digests so no raw phone numbers or identifiers are stored in quota keys.
    """

    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        rate_limits: AuthRateLimitRepository | None = None,
    ) -> None:
        self._database = database
        self._settings = settings
        self._limits = (
            rate_limits
            if rate_limits is not None
            else AuthRateLimitRepository(database)
        )

    def _secret(self) -> str:
        secret = self._settings.auth_otp_secret
        if secret is None:
            raise ValueError("Authentication OTP secret is required")
        return secret.get_secret_value()

    def _digest(self, domain: str, value: str) -> str:
        return hmac_sha256(self._secret(), domain, value)

    def is_country_allowed(self, phone_number: str) -> bool:
        allowed = self._settings.auth_sms_allowed_countries
        try:
            parsed = phonenumbers.parse(phone_number, None)
        except phonenumbers.NumberParseException:
            return False
        if parsed.country_code is None:
            return False
        region = phonenumbers.region_code_for_number(parsed)
        matches = {
            code
            for code in phonenumbers.region_codes_for_country_code(parsed.country_code)
            if phonenumbers.is_valid_number_for_region(parsed, code)
        }
        return (
            region in phonenumbers.SUPPORTED_REGIONS
            and matches == {region}
            and phonenumbers.is_valid_number(parsed)
            and phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
            == phone_number
            and (
                region in allowed
                or (
                    not allowed
                    and self._settings.auth_sms_provider in ("mock", "disabled")
                )
            )
        )

    async def reserve(
        self,
        *,
        phone_number: str,
        user_id: MongoObjectId | None,
        notification: bool = False,
        authorize: Callable[[AsyncClientSession], Awaitable[bool]] | None = None,
    ) -> None:
        """Reserve all windows together. Rejections never debit other buckets."""
        if not self.is_country_allowed(phone_number):
            raise QuotaBlocked("sms_country_blocked", utc_now())
        settings = self._settings
        buckets = [
            (
                "dest",
                self._digest("sms_destination", phone_number),
                settings.auth_sms_hourly_destination_max,
                settings.auth_sms_daily_destination_max,
                "sms_destination_quota_exceeded",
            )
        ]
        if user_id is not None:
            buckets.append(
                (
                    "acct",
                    self._digest("sms_account", str(user_id)),
                    settings.auth_sms_hourly_account_max,
                    settings.auth_sms_daily_account_max,
                    "sms_account_quota_exceeded",
                )
            )
        if settings.auth_sms_circuit_breaker_enabled:
            buckets.append(
                (
                    "global",
                    self._digest("sms_global", "all"),
                    settings.auth_sms_global_hourly_max,
                    settings.auth_sms_global_daily_max,
                    "sms_circuit_breaker_open",
                )
            )

        async def apply(session: AsyncClientSession) -> None:
            now = utc_now()
            for name, digest, hourly, daily, reason in buckets:
                for period, seconds, limit in (
                    ("daily", DAY_SECONDS, daily),
                    ("hourly", HOUR_SECONDS, hourly),
                ):
                    # Keep the last slot in every shared window available for OTPs.
                    ceiling = limit - int(notification)
                    counter, _ = await self._limits.increment(
                        scope=f"sms_{name}_{period}",
                        identifier_hash=digest,
                        window_seconds=seconds,
                        session=session,
                        at=now,
                    )
                    if counter.count > ceiling:
                        raise QuotaBlocked(reason, counter.expires_at)
            if authorize is not None and not await authorize(session):
                raise StaleReservation

        async with self._database.client.start_session() as session:
            # Concurrent first upserts may race on the unique window index.
            for attempt in range(3):
                try:
                    await session.with_transaction(apply)
                    return
                except DuplicateKeyError:
                    if attempt == 2:
                        raise

    async def consume_quota(
        self,
        *,
        phone_number: str,
        user_id: MongoObjectId | None = None,
    ) -> tuple[bool, str | None]:
        try:
            await self.reserve(phone_number=phone_number, user_id=user_id)
        except QuotaBlocked as blocked:
            return False, blocked.reason
        return True, None
