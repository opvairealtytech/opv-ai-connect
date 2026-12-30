"""Strictly offline custom SMS OTP adapter tests with generated test material."""

import json
import secrets
import ssl
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import phonenumbers
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import AuthWorkerSettings, Settings
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome, submit
from app.integrations.otp.factory import build_sms_provider
from app.integrations.otp.providers import HttpSmsOtpProvider, MockOtpProvider
from app.integrations.otp.twofactor import TwoFactorSmsOtpProvider
from scripts.auth_delivery_worker import run_worker


def _settings(**overrides: Any) -> AuthWorkerSettings:
    values: dict[str, Any] = dict(
        environment="testing",
        auth_sms_provider="2factor",
        auth_sms_allowed_countries=("IN",),
        twofactor_template_name="OFFLINE_OTP",
        twofactor_test_key=SecretStr("offline_" + secrets.token_urlsafe(24)),
    )
    return AuthWorkerSettings(_env_file=None, **(values | overrides))


def _mobile() -> str:
    example = phonenumbers.example_number_for_type(
        "IN", phonenumbers.PhoneNumberType.MOBILE
    )
    assert example is not None
    return phonenumbers.format_number(example, phonenumbers.PhoneNumberFormat.E164)


@pytest.mark.parametrize(
    "overrides",
    [
        {"environment": "development"},
        {"environment": "staging"},
        {"environment": "production"},
        {"auth_sms_allowed_countries": ()},
        {"auth_sms_allowed_countries": ("IN", "US")},
        {"auth_sms_allowed_countries": ("GB",)},
        {"auth_sms_circuit_breaker_enabled": False},
        {"twofactor_template_name": None},
        {"twofactor_template_name": "AUTOGEN"},
        {"twofactor_template_name": "bad/template"},
        {"twofactor_template_name": "invalid\nheader"},
        {"twofactor_template_name": "x" * 65},
        {"twofactor_test_key": None},
        {"twofactor_test_key": "not-a-test-key"},
        {"twofactor_test_key": "offline_" + "x" * 20 + "/"},
        {"auth_sms_url": "https://example.invalid/"},
        {"auth_sms_token": SecretStr("invalid")},
        {"twofactor_timeout_seconds": 0},
        {"twofactor_timeout_seconds": 16},
    ],
)
def test_invalid_twofactor_configuration(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(**overrides)
    assert "input_value" not in str(error.value)


def test_factories_no_credential_serialization() -> None:
    settings = _settings()
    assert "twofactor_test_key" not in repr(settings)
    assert "twofactor_test_key" not in settings.model_dump()
    assert isinstance(build_sms_provider(settings), TwoFactorSmsOtpProvider)
    assert (
        build_sms_provider(
            Settings(
                _env_file=None,
                environment="testing",
                auth_sms_provider="2factor",
                auth_sms_allowed_countries=("IN",),
            )
        )
        is None
    )
    assert isinstance(
        build_sms_provider(Settings(_env_file=None, auth_sms_provider="mock")),
        MockOtpProvider,
    )
    assert isinstance(
        build_sms_provider(
            Settings(
                _env_file=None,
                auth_sms_provider="http",
                auth_sms_url="https://example.invalid",
                auth_sms_token=SecretStr("synthetic"),
                auth_sms_sender="test",
                auth_sms_allowed_countries=("IN",),
            )
        ),
        HttpSmsOtpProvider,
    )


@pytest.mark.asyncio
async def test_live_gate_precedes_database_dns_and_request() -> None:
    settings = _settings()
    provider = TwoFactorSmsOtpProvider(settings)
    with (
        patch("scripts.auth_delivery_worker.MongoDatabase") as mongo,
        patch("socket.getaddrinfo") as dns,
        patch("http.client.HTTPSConnection.request") as request,
    ):
        with pytest.raises(SystemExit, match="offline"):
            await run_worker(settings)
        outcome = await submit(
            provider.send(_mobile(), "0" * 6, idempotency_key="local"), sms=True
        )
        assert outcome is DeliveryOutcome.CONFIGURATION
        mongo.assert_not_called()
        dns.assert_not_called()
        request.assert_not_called()


@pytest.mark.asyncio
async def test_custom_post_uses_backend_digits_and_verified_tls() -> None:
    settings = _settings()
    assert settings.twofactor_test_key
    phone = _mobile()
    code = f"{secrets.randbelow(100000):06d}"
    provider = TwoFactorSmsOtpProvider(settings)
    with patch("app.integrations.otp.twofactor._OfflineHTTPSConnection") as https:
        conn = https.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = json.dumps(
            {"Status": "Success", "Details": str(uuid4()).upper()}
        ).encode()
        await provider.send(phone, code, idempotency_key="private-local-id")
        https.assert_called_once()
        assert https.call_args.args == ("2factor.in",)
        assert https.call_args.kwargs["timeout"] == 10
        tls = https.call_args.kwargs["context"]
        assert tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED
        conn.set_debuglevel.assert_called_once_with(0)
        conn.request.assert_called_once()
        method, path = conn.request.call_args.args
        assert method == "POST"
        assert all(
            value not in path
            for value in (phone, code, settings.twofactor_test_key.get_secret_value())
        )
        assert path == "/API/V1/OTP/SEND"
        request = conn.request.call_args.kwargs
        assert request["headers"] == {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-API-Key": settings.twofactor_test_key.get_secret_value(),
        }
        assert json.loads(request["body"]) == {
            "to": phone,
            "template_name": "OFFLINE_OTP",
            "var1": code,
        }
        assert (
            settings.twofactor_test_key.get_secret_value().encode()
            not in request["body"]
        )
        conn.close.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phone", "code"),
    [
        ("+14155552671", "0" * 6),
        ("not-a-phone", "0" * 6),
        (_mobile()[1:], "0" * 6),
        (_mobile() + "/", "0" * 6),
        (_mobile(), "AUTOGEN"),
        (_mobile(), "0" * 5),
        (_mobile(), "0" * 6 + "\n"),
        (_mobile(), "\uff10" * 6),
    ],
)
async def test_only_canonical_indian_mobiles_and_backend_digits(
    phone: str, code: str
) -> None:
    with patch("app.integrations.otp.twofactor._OfflineHTTPSConnection") as https:
        outcome = await submit(
            TwoFactorSmsOtpProvider(_settings()).send(
                phone, code, idempotency_key="local"
            ),
            sms=True,
        )
        assert outcome is DeliveryOutcome.PERMANENT
        https.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "raw", "expected"),
    [
        (401, b"", DeliveryOutcome.CONFIGURATION),
        (403, b"", DeliveryOutcome.CONFIGURATION),
        (302, b"", DeliveryOutcome.CONFIGURATION),
        (307, b"", DeliveryOutcome.CONFIGURATION),
        (429, b'{"Status":"Error"}', DeliveryOutcome.RETRYABLE),
        (429, b"", DeliveryOutcome.AMBIGUOUS),
        (429, b'{"Status":"Success"}', DeliveryOutcome.AMBIGUOUS),
        (408, b"", DeliveryOutcome.AMBIGUOUS),
        (500, b"", DeliveryOutcome.AMBIGUOUS),
        (503, b"", DeliveryOutcome.AMBIGUOUS),
        (400, b"", DeliveryOutcome.PERMANENT),
        (200, b'{"Status":"Error","Details":"denied"}', DeliveryOutcome.PERMANENT),
        (
            200,
            b'{"Status":"Success","Details":"OTP Matched"}',
            DeliveryOutcome.AMBIGUOUS,
        ),
        (200, b'{"Status":"Success"}', DeliveryOutcome.AMBIGUOUS),
        (200, b'{"Status":"Error","Status":"Success"}', DeliveryOutcome.AMBIGUOUS),
        (200, b"[]", DeliveryOutcome.AMBIGUOUS),
        (200, b"invalid", DeliveryOutcome.AMBIGUOUS),
        (200, b" " * 4097, DeliveryOutcome.AMBIGUOUS),
    ],
)
async def test_response_contract(
    status: int, raw: bytes, expected: DeliveryOutcome
) -> None:
    with patch("app.integrations.otp.twofactor._OfflineHTTPSConnection") as https:
        conn = https.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = status
        response.read.return_value = raw
        outcome = await submit(
            TwoFactorSmsOtpProvider(_settings()).send(
                _mobile(), "0" * 6, idempotency_key="local"
            ),
            sms=True,
        )
        assert outcome is expected
        https.assert_called_once()
        conn.request.assert_called_once()
        conn.close.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", [TimeoutError, ConnectionResetError, ssl.SSLCertVerificationError]
)
async def test_no_sensitive_exception_chain_or_logs(
    failure: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    import traceback

    phone = _mobile()
    code = f"{secrets.randbelow(1000000):06d}"
    settings = _settings()
    assert settings.twofactor_test_key
    key = settings.twofactor_test_key.get_secret_value()
    with patch("app.integrations.otp.twofactor._OfflineHTTPSConnection") as https:
        conn = https.return_value
        conn.request.side_effect = failure(f"X-API-Key={key} to={phone} var1={code}")
        with pytest.raises(DeliveryFailure) as exc:
            await TwoFactorSmsOtpProvider(settings).send(
                phone, code, idempotency_key="local"
            )
        assert exc.value.__context__ is None and exc.value.__cause__ is None
        assert exc.value.outcome is (
            DeliveryOutcome.CONFIGURATION
            if failure is ssl.SSLCertVerificationError
            else DeliveryOutcome.AMBIGUOUS
        )
        trace = "".join(traceback.format_exception(exc.value)) + caplog.text
        for value in ("https://", "/API/V1/", key, phone[1:], code):
            assert value not in trace
        conn.request.assert_called_once()


@pytest.mark.asyncio
async def test_template_is_selected_per_worker_without_legacy_fallback() -> None:
    with patch("app.integrations.otp.twofactor._OfflineHTTPSConnection") as https:
        conn = https.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 404
        response.read.return_value = b""
        for name in ("PRODUCT_A_FIXTURE", "PRODUCT_B_FIXTURE"):
            provider = TwoFactorSmsOtpProvider(_settings(twofactor_template_name=name))
            outcome = await submit(
                provider.send(_mobile(), "0" * 6, idempotency_key="local"), sms=True
            )
            assert outcome is DeliveryOutcome.CONFIGURATION
            assert conn.request.call_args.args == ("POST", "/API/V1/OTP/SEND")
            assert (
                json.loads(conn.request.call_args.kwargs["body"])["template_name"]
                == name
            )
        assert conn.request.call_count == 2
