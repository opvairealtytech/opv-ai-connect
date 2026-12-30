"""Security and contract tests for the gated 2Factor live transport."""

import json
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
from app.integrations.otp.twofactor_live import TwoFactorLiveSmsOtpProvider
from scripts.auth_delivery_worker import run_worker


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
        "auth_sms_provider": "2factor_live",
        "auth_sms_allowed_countries": ("IN",),
        "twofactor_template_name": "OPV_PRORTAL",
        "twofactor_api_key": SecretStr("local_test_only_0123456789"),
        "twofactor_allowed_numbers": (_mobile(),),
        "twofactor_live_enabled": True,
        "twofactor_account_compatibility_confirmed": True,
        "twofactor_template_approval_confirmed": True,
    }
    return AuthWorkerSettings(**(values | overrides))


def test_worker_live_configuration_is_explicit_and_secret_safe() -> None:
    settings = _settings()
    assert isinstance(build_sms_provider(settings), TwoFactorLiveSmsOtpProvider)
    assert "local_test_only_0123456789" not in repr(settings)
    assert "local_test_only_0123456789" not in str(settings.model_dump())
    assert settings.twofactor_allowed_numbers[0] not in str(settings.model_dump())


@pytest.mark.parametrize(
    "overrides",
    [
        {"environment": "production"},
        {"environment": "staging"},
        {"auth_sms_allowed_countries": ("US",)},
        {"auth_sms_circuit_breaker_enabled": False},
        {"twofactor_live_enabled": False},
        {"twofactor_account_compatibility_confirmed": False},
        {"twofactor_template_approval_confirmed": False},
        {"twofactor_template_name": "AUTOGEN"},
        {"twofactor_template_name": None},
        {"twofactor_api_key": None},
        {"twofactor_api_key": SecretStr("bad")},
        {"twofactor_allowed_numbers": ()},
        {"twofactor_allowed_numbers": (_mobile(), _mobile())},
        {"twofactor_allowed_numbers": ("+14155550123",)},
        {"auth_sms_url": "https://example.invalid"},
        {"auth_sms_token": SecretStr("not-used")},
    ],
)
def test_live_configuration_fails_closed(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(**overrides)
    assert "local_test_only_0123456789" not in str(error.value)


def test_api_can_enqueue_without_worker_credentials() -> None:
    api_settings = Settings(
        _env_file=None,
        environment="development",
        auth_sms_provider="2factor_live",
        auth_sms_allowed_countries=("IN",),
    )
    assert build_sms_provider(api_settings) is None


@pytest.mark.asyncio
async def test_live_worker_refuses_to_start_without_selected_one_shot() -> None:
    settings = _settings()
    with patch("scripts.auth_delivery_worker.MongoDatabase") as mongo:
        with pytest.raises(SystemExit, match="one-shot"):
            await run_worker(settings)
        mongo.assert_not_called()


@pytest.mark.asyncio
async def test_live_request_uses_exact_allowlist_backend_code_and_verified_tls() -> (
    None
):
    settings = _settings()
    provider = TwoFactorLiveSmsOtpProvider(settings)
    phone = settings.twofactor_allowed_numbers[0]
    with patch("app.integrations.otp.twofactor_live.HTTPSConnection") as https:
        connection = https.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"status":"sent","session_id":"fixture-123"}'

        outcome = await submit(
            provider.send(phone, "012345", idempotency_key="local-challenge"),
            sms=True,
        )

        assert outcome is DeliveryOutcome.ACCEPTED
        assert https.call_args.args[0] == "2factor.in"
        context = https.call_args.kwargs["context"]
        assert context.check_hostname
        assert context.verify_mode == ssl.CERT_REQUIRED
        connection.connect.assert_called_once_with()
        connection.request.assert_called_once()
        assert connection.request.call_args.args[:2] == (
            "POST",
            "/API/V1/OTP/SEND",
        )
        request = connection.request.call_args.kwargs
        assert request["headers"]["X-API-Key"] == "local_test_only_0123456789"
        assert json.loads(request["body"]) == {
            "to": phone,
            "template_name": "OPV_PRORTAL",
            "var1": "012345",
        }
        calls = [str(call) for call in connection.mock_calls]
        assert calls.index("call.connect()") < next(
            index
            for index, call in enumerate(calls)
            if call.startswith("call.request(")
        )
        connection.close.assert_called_once_with()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (200, b'{"status":"sent","session_id":"accepted-1"}', DeliveryOutcome.ACCEPTED),
        (200, b'{"status":"error","session_id":"denied"}', DeliveryOutcome.AMBIGUOUS),
        (
            200,
            b'{"status":"error","status":"sent","session_id":"duplicate"}',
            DeliveryOutcome.AMBIGUOUS,
        ),
        (200, b'{"status":"sent","session_id":"bad id"}', DeliveryOutcome.AMBIGUOUS),
        (
            200,
            b'{"status":"sent","session_id":"x","extra":true}',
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
async def test_live_response_contract_is_conservative(
    status: int, body: bytes, expected: DeliveryOutcome
) -> None:
    with patch("app.integrations.otp.twofactor_live.HTTPSConnection") as https:
        connection = https.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = status
        response.read.return_value = body
        outcome = await submit(
            TwoFactorLiveSmsOtpProvider(_settings()).send(
                _mobile(), "123456", idempotency_key="fixture"
            ),
            sms=True,
        )
        assert outcome is expected
        connection.request.assert_called_once()
        connection.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_nonallowlisted_or_invalid_otp_never_contacts_provider() -> None:
    provider = TwoFactorLiveSmsOtpProvider(_settings())
    with patch("app.integrations.otp.twofactor_live.HTTPSConnection") as https:
        for destination, code in (("+919999999999", "123456"), (_mobile(), "12345")):
            outcome = await submit(
                provider.send(destination, code, idempotency_key="fixture"),
                sms=True,
            )
            assert outcome is DeliveryOutcome.PERMANENT
        https.assert_not_called()


@pytest.mark.asyncio
async def test_transport_failure_hides_exception_details() -> None:
    phone = _mobile()
    key = "local_test_only_0123456789"
    code = "654321"
    with patch("app.integrations.otp.twofactor_live.HTTPSConnection") as https:
        connection = https.return_value
        connection.connect.side_effect = TimeoutError(
            f"X-API-Key={key} to={phone} var1={code}"
        )
        with pytest.raises(Exception) as error:
            await TwoFactorLiveSmsOtpProvider(_settings()).send(
                phone, code, idempotency_key="fixture"
            )
        rendered = "".join(traceback.format_exception(error.value))
        assert error.value.__cause__ is None
        for secret in (key, phone[1:], code):
            assert secret not in rendered
