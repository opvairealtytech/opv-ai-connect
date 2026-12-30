"""Tests for 2Factor's URL-based Custom OTP transport; no network calls."""

import ssl
import traceback
from typing import Any
from unittest.mock import patch

import phonenumbers
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import AuthWorkerSettings, Settings
from app.integrations.delivery import DeliveryOutcome, submit
from app.integrations.otp.factory import build_sms_provider
from app.integrations.otp.twofactor_custom_live import (
    TwoFactorCustomLiveSmsOtpProvider,
)


def _mobile() -> str:
    example = phonenumbers.example_number_for_type(
        "IN", phonenumbers.PhoneNumberType.MOBILE
    )
    assert example is not None
    return phonenumbers.format_number(example, phonenumbers.PhoneNumberFormat.E164)


def _settings(**overrides: Any) -> AuthWorkerSettings:
    values: dict[str, Any] = {
        "_env_file": None,
        "environment": "development",
        "auth_sms_provider": "2factor_custom_live",
        "auth_sms_allowed_countries": ("IN",),
        "twofactor_template_name": "OPV_PRORTAL",
        "twofactor_api_key": SecretStr("local_test_only_0123456789"),
        "twofactor_allowed_numbers": (_mobile(),),
        "twofactor_live_enabled": True,
        "twofactor_account_compatibility_confirmed": True,
        "twofactor_template_approval_confirmed": True,
    }
    return AuthWorkerSettings(**(values | overrides))


def test_custom_transport_is_explicit_and_worker_only() -> None:
    settings = _settings()
    assert isinstance(build_sms_provider(settings), TwoFactorCustomLiveSmsOtpProvider)
    assert (
        build_sms_provider(
            Settings(
                _env_file=None,
                environment="development",
                auth_sms_provider="2factor_custom_live",
                auth_sms_allowed_countries=("IN",),
            )
        )
        is None
    )
    assert "local_test_only_0123456789" not in repr(settings)


@pytest.mark.parametrize(
    "overrides",
    [
        {"environment": "production"},
        {"environment": "testing"},
        {"auth_sms_allowed_countries": ("US",)},
        {"auth_sms_circuit_breaker_enabled": False},
        {"twofactor_live_enabled": False},
        {"twofactor_account_compatibility_confirmed": False},
        {"twofactor_template_approval_confirmed": False},
        {"twofactor_api_key": None},
        {"twofactor_allowed_numbers": ()},
        {"twofactor_template_name": "AUTOGEN"},
    ],
)
def test_custom_live_settings_fail_closed(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _settings(**overrides)


@pytest.mark.asyncio
async def test_custom_path_uses_encoded_sensitive_segments_and_verified_tls() -> None:
    settings = _settings()
    phone = settings.twofactor_allowed_numbers[0]
    with patch("app.integrations.otp.twofactor_custom_live.HTTPSConnection") as https:
        connection = https.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"Status":"Success","Details":"session-123"}'

        outcome = await submit(
            TwoFactorCustomLiveSmsOtpProvider(settings).send(
                phone, "012345", idempotency_key="local-challenge"
            ),
            sms=True,
        )

        assert outcome is DeliveryOutcome.ACCEPTED
        assert https.call_args.args[0] == "2factor.in"
        context = https.call_args.kwargs["context"]
        assert context.check_hostname
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert connection.connect.call_count == 1
        connection.request.assert_called_once()
        method, target = connection.request.call_args.args[:2]
        assert method == "GET"
        assert target == (
            f"/API/V1/local_test_only_0123456789/SMS/{phone.replace('+', '%2B')}"
            "/012345/OPV_PRORTAL"
        )
        assert "local_test_only_0123456789" not in str(
            connection.request.call_args.kwargs["headers"]
        )
        connection.close.assert_called_once_with()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "response_body", "expected"),
    [
        (200, b'{"Status":"Success","Details":"session-1"}', DeliveryOutcome.ACCEPTED),
        (200, b'{"Status":"Error","Details":"denied"}', DeliveryOutcome.AMBIGUOUS),
        (
            200,
            b'{"Status":"Success","Status":"Success","Details":"session-1"}',
            DeliveryOutcome.AMBIGUOUS,
        ),
        (
            200,
            b'{"Status":"Success","Details":"bad session"}',
            DeliveryOutcome.AMBIGUOUS,
        ),
        (
            200,
            b'{"Status":"Success","Details":"x","extra":true}',
            DeliveryOutcome.AMBIGUOUS,
        ),
        (302, b"", DeliveryOutcome.CONFIGURATION),
        (401, b"", DeliveryOutcome.CONFIGURATION),
        (400, b"", DeliveryOutcome.PERMANENT),
        (408, b"", DeliveryOutcome.AMBIGUOUS),
        (429, b"", DeliveryOutcome.AMBIGUOUS),
        (503, b"", DeliveryOutcome.AMBIGUOUS),
        (200, b" " * 4097, DeliveryOutcome.AMBIGUOUS),
    ],
)
async def test_custom_response_contract_is_strict_and_never_redirects(
    status: int, response_body: bytes, expected: DeliveryOutcome
) -> None:
    with patch("app.integrations.otp.twofactor_custom_live.HTTPSConnection") as https:
        connection = https.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = status
        response.read.return_value = response_body

        outcome = await submit(
            TwoFactorCustomLiveSmsOtpProvider(_settings()).send(
                _mobile(), "123456", idempotency_key="fixture"
            ),
            sms=True,
        )

        assert outcome is expected
        connection.request.assert_called_once()
        connection.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_invalid_destination_and_code_never_construct_request() -> None:
    provider = TwoFactorCustomLiveSmsOtpProvider(_settings())
    with patch("app.integrations.otp.twofactor_custom_live.HTTPSConnection") as https:
        for destination, code in (("+919999999999", "123456"), (_mobile(), "12345")):
            assert (
                await submit(
                    provider.send(destination, code, idempotency_key="fixture"),
                    sms=True,
                )
                is DeliveryOutcome.PERMANENT
            )
        https.assert_not_called()


@pytest.mark.asyncio
async def test_exception_redacts_entire_sensitive_request_target() -> None:
    api_key = "local_test_only_0123456789"
    phone = _mobile()
    code = "654321"
    with patch("app.integrations.otp.twofactor_custom_live.HTTPSConnection") as https:
        connection = https.return_value
        connection.request.side_effect = RuntimeError(
            f"https://2factor.in/API/V1/{api_key}/SMS/{phone}/{code}/OPV_PRORTAL"
        )
        with pytest.raises(Exception) as error:
            await TwoFactorCustomLiveSmsOtpProvider(_settings()).send(
                phone, code, idempotency_key="fixture"
            )
        rendered = "".join(traceback.format_exception(error.value))
        assert error.value.__cause__ is None
        assert str(error.value) == "ambiguous_submission"
        for sensitive in (api_key, phone, code, "https://2factor.in/API/V1"):
            assert sensitive not in rendered
