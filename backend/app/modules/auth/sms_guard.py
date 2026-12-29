"""Atomic SMS delivery quota, circuit breaker, and destination country guard."""

from __future__ import annotations

import phonenumbers

from app.core.config import Settings
from app.db.base import MongoObjectId
from app.db.repository import Database
from app.modules.auth.privacy import hmac_sha256
from app.modules.auth.rate_limit_repository import AuthRateLimitRepository

HOUR_SECONDS = 3600
DAY_SECONDS = 86400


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
        if not allowed:
            return True
        try:
            parsed = phonenumbers.parse(phone_number, None)
        except phonenumbers.NumberParseException:
            return False
        if not phonenumbers.is_valid_number(parsed):
            return False
        region = phonenumbers.region_code_for_number(parsed)
        if region is not None and region.upper() in allowed:
            return True
        if parsed.country_code is None:
            return False
        regions = phonenumbers.region_codes_for_country_code(parsed.country_code)
        return any(code.upper() in allowed for code in regions)

    async def _check_and_increment(
        self,
        *,
        scope: str,
        identifier_hash: str,
        window_seconds: int,
        maximum: int,
    ) -> bool:
        counter, _ = await self._limits.increment(
            scope=scope,
            identifier_hash=identifier_hash,
            window_seconds=window_seconds,
        )
        return counter.count <= maximum

    async def consume_quota(
        self,
        *,
        phone_number: str,
        user_id: MongoObjectId | None = None,
    ) -> tuple[bool, str | None]:
        """Atomically check destination country and consume SMS delivery quotas.

        Returns ``(True, None)`` when delivery is permitted, or
        ``(False, reason_code)`` when blocked.
        """
        if not self.is_country_allowed(phone_number):
            return False, "sms_country_blocked"

        global_hash = self._digest("sms_global", "all")
        if self._settings.auth_sms_circuit_breaker_enabled:
            if not await self._check_and_increment(
                scope="sms_global_hourly",
                identifier_hash=global_hash,
                window_seconds=HOUR_SECONDS,
                maximum=self._settings.auth_sms_global_hourly_max,
            ):
                return False, "sms_circuit_breaker_open"
            if not await self._check_and_increment(
                scope="sms_global_daily",
                identifier_hash=global_hash,
                window_seconds=DAY_SECONDS,
                maximum=self._settings.auth_sms_global_daily_max,
            ):
                return False, "sms_circuit_breaker_open"

        dest_hash = self._digest("sms_destination", phone_number)
        if not await self._check_and_increment(
            scope="sms_dest_hourly",
            identifier_hash=dest_hash,
            window_seconds=HOUR_SECONDS,
            maximum=self._settings.auth_sms_hourly_destination_max,
        ):
            return False, "sms_destination_quota_exceeded"
        if not await self._check_and_increment(
            scope="sms_dest_daily",
            identifier_hash=dest_hash,
            window_seconds=DAY_SECONDS,
            maximum=self._settings.auth_sms_daily_destination_max,
        ):
            return False, "sms_destination_quota_exceeded"

        if user_id is not None:
            acct_hash = self._digest("sms_account", str(user_id))
            if not await self._check_and_increment(
                scope="sms_acct_hourly",
                identifier_hash=acct_hash,
                window_seconds=HOUR_SECONDS,
                maximum=self._settings.auth_sms_hourly_account_max,
            ):
                return False, "sms_account_quota_exceeded"
            if not await self._check_and_increment(
                scope="sms_acct_daily",
                identifier_hash=acct_hash,
                window_seconds=DAY_SECONDS,
                maximum=self._settings.auth_sms_daily_account_max,
            ):
                return False, "sms_account_quota_exceeded"

        return True, None
