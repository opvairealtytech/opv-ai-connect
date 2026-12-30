"""COM-1 regression tests. No provider or database network calls."""

from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import AsyncMock, Mock, patch
from urllib.error import HTTPError

import pytest
from bson import ObjectId
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.db.base import utc_now
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome, can_send, submit
from app.integrations.otp.providers import HttpSmsOtpProvider, MockOtpProvider
from app.modules.auth.sms_guard import QuotaBlocked, SmsDeliveryGuard
from tests.unit.test_phase_d2_abuse_protection import _make_guard_db, _make_settings


def test_explicit_supported_sms_countries() -> None:
    with pytest.raises(ValidationError, match="AUTH_SMS_ALLOWED_COUNTRIES"):
        Settings(_env_file=None, auth_sms_provider="http")
    with pytest.raises(ValidationError, match="AUTH_SMS_ALLOWED_COUNTRIES"):
        Settings(_env_file=None, auth_sms_allowed_countries=("ZZ",))
    settings = Settings(
        _env_file=None,
        auth_sms_provider="http",
        auth_sms_allowed_countries=(" in ", "IN"),
    )
    assert settings.auth_sms_allowed_countries == ("IN",)


@pytest.mark.parametrize(
    "phone",
    [
        "invalid",
        "+44",
        "+447400123456 ext 3",
        "07400123456",
        "+18005550199",
        "+80012345678",
    ],
)
def test_invalid_or_ambiguous_destinations_fail_closed(phone: str) -> None:
    guard = SmsDeliveryGuard(
        cast(Any, _make_guard_db()),
        _make_settings(auth_sms_allowed_countries=("GB", "US")),
    )
    assert not guard.is_country_allowed(phone)


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["destination", "account", "global"])
async def test_daily_limits_across_hour_windows(
    scope: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(
        auth_sms_daily_destination_max=1 if scope == "destination" else 10,
        auth_sms_daily_account_max=1 if scope == "account" else 10,
        auth_sms_global_daily_max=1 if scope == "global" else 10,
    )
    db = _make_guard_db()
    guard = SmsDeliveryGuard(cast(Any, db), settings)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    now = start
    monkeypatch.setattr("app.modules.auth.sms_guard.utc_now", lambda: now)
    user = ObjectId()
    await guard.reserve(phone_number="+447400123456", user_id=user)
    now += timedelta(hours=2)
    with pytest.raises(QuotaBlocked) as err:
        await guard.reserve(phone_number="+447400123456", user_id=user)
    assert err.value.reset_at == start + timedelta(days=1)
    assert all(row["count"] == 1 for row in db.store["auth_rate_limits"])
    now = start + timedelta(days=1)
    await guard.reserve(phone_number="+447400123456", user_id=user)


@pytest.mark.asyncio
async def test_lease_or_storage_failure_cannot_authorize() -> None:
    now = utc_now()
    assert not can_send(None, now + timedelta(hours=1))
    assert not can_send(now + timedelta(seconds=29), now + timedelta(hours=1))
    assert not can_send(now + timedelta(minutes=1), now)
    db = _make_guard_db()
    guard = SmsDeliveryGuard(cast(Any, db), _make_settings())
    with pytest.raises(RuntimeError):
        await guard.reserve(
            phone_number="+447400123456",
            user_id=ObjectId(),
            authorize=AsyncMock(side_effect=RuntimeError),
        )
    assert not db.store["auth_rate_limits"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        (401, DeliveryOutcome.CONFIGURATION),
        (400, DeliveryOutcome.PERMANENT),
        (429, DeliveryOutcome.RETRYABLE),
        (503, DeliveryOutcome.AMBIGUOUS),
        (408, DeliveryOutcome.AMBIGUOUS),
        (0, DeliveryOutcome.AMBIGUOUS),
    ],
)
async def test_sms_failure_classification(
    status: int, outcome: DeliveryOutcome
) -> None:
    provider = HttpSmsOtpProvider(
        endpoint="https://example.invalid/", token=SecretStr("synthetic"), sender="test"
    )
    error = (
        HTTPError("https://example.invalid/", status, "synthetic", Mock(), None)
        if status
        else TimeoutError()
    )
    with patch("app.integrations.otp.providers.build_opener") as opener:
        opener.return_value.open.side_effect = error
        assert (
            await submit(
                provider.send("synthetic", "synthetic", idempotency_key="test"),
                sms=True,
            )
            is outcome
        )
        opener.return_value.open.assert_called_once()


@pytest.mark.asyncio
async def test_legacy_and_explicit_outcomes() -> None:
    provider = MockOtpProvider()
    assert (
        await submit(
            provider.send("synthetic", "synthetic", idempotency_key="test"), sms=True
        )
        is DeliveryOutcome.ACCEPTED
    )
    provider.failure = True
    assert (
        await submit(
            provider.send("synthetic", "synthetic", idempotency_key="test"), sms=True
        )
        is DeliveryOutcome.RETRYABLE
    )
    for sms, expected in [
        (True, DeliveryOutcome.AMBIGUOUS),
        (False, DeliveryOutcome.RETRYABLE),
    ]:
        assert await submit(AsyncMock(side_effect=TimeoutError)(), sms=sms) is expected
    for outcome in DeliveryOutcome:
        if outcome is not DeliveryOutcome.ACCEPTED:
            assert (
                await submit(
                    AsyncMock(side_effect=DeliveryFailure(outcome))(), sms=True
                )
                is outcome
            )
