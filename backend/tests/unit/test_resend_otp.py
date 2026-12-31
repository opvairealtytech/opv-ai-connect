"""Offline contract tests. Replace the connection before constructing the worker."""

import json
import secrets
import ssl
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import RESEND_ADDRESS, AuthWorkerSettings, Settings
from app.db.base import utc_now
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome, submit
from app.integrations.otp.factory import build_email_provider
from app.integrations.otp.providers import (
    EmailOtpContext,
    MockOtpProvider,
    SmtpEmailOtpProvider,
)
from app.integrations.otp.resend import ResendEmailOtpProvider
from app.integrations.resend import ResendTransport
from app.modules.auth.models import OtpPurpose


def _credential() -> SecretStr:
    return SecretStr("re_" + secrets.token_urlsafe(24))


def _context(purpose: OtpPurpose = OtpPurpose.LOGIN_EMAIL) -> EmailOtpContext:
    now = utc_now()
    return EmailOtpContext(purpose, now, now + timedelta(seconds=173))


def _worker(**overrides: Any) -> AuthWorkerSettings:
    values: dict[str, Any] = dict(
        auth_email_provider="resend",
        auth_email_from=RESEND_ADDRESS,
        resend_api_key=_credential(),
        resend_allowed_recipients=("customer@example.org", "a@example.org"),
    )
    return AuthWorkerSettings(_env_file=None, **(values | overrides))


def _provider() -> ResendEmailOtpProvider:
    provider = build_email_provider(_worker())
    assert isinstance(provider, ResendEmailOtpProvider)
    return provider


def test_worker_only_and_legacy_factories() -> None:
    api = Settings(
        _env_file=None, auth_email_provider="resend", auth_email_from=RESEND_ADDRESS
    )
    assert build_email_provider(api) is None
    assert not hasattr(api, "resend_api_key")
    worker = _worker()
    assert "resend_api_key" not in worker.model_dump()
    assert "resend_api_key" not in repr(worker)
    assert isinstance(
        build_email_provider(Settings(_env_file=None, auth_email_provider="mock")),
        MockOtpProvider,
    )
    assert isinstance(
        build_email_provider(
            Settings(
                _env_file=None,
                auth_email_provider="smtp",
                auth_email_from=RESEND_ADDRESS,
                auth_smtp_host="example.invalid",
            )
        ),
        SmtpEmailOtpProvider,
    )


@pytest.mark.parametrize(
    "values",
    [
        {"auth_email_from": "other@example.org"},
        {"auth_email_from": None},
        {"resend_timeout_seconds": 0},
        {"resend_timeout_seconds": 16},
        {"resend_allowed_recipients": ()},
        {"resend_allowed_recipients": ("*@example.org",)},
        {"resend_allowed_recipients": ("BAD@example.org",)},
        {"resend_allowed_recipients": ("invalid",)},
        {"resend_api_key": None},
        {"resend_api_key": " "},
        {"resend_api_key": "bad\r\nheader"},
    ],
)
def test_invalid_settings(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as error:
        _worker(**values)
    assert "input_value" not in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "purpose", [p for p in OtpPurpose if p.value.endswith("email")]
)
async def test_templates_tls_and_retries(purpose: OtpPurpose) -> None:
    context = _context(purpose)
    reference = secrets.token_urlsafe(24)
    provider = _provider()
    code = f"{secrets.randbelow(100000):06d}"
    with patch("app.integrations.resend.HTTPSConnection") as https:
        conn = https.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = json.dumps({"id": str(uuid4())}).encode()
        for key in (reference, reference, secrets.token_urlsafe(24)):
            await provider.send(
                "customer@example.org", code, idempotency_key=key, context=context
            )
        assert https.call_args.args == ("api.resend.com",)
        tls = https.call_args.kwargs["context"]
        assert tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED
        assert https.call_args.kwargs["timeout"] == 10
        first, second, third = conn.request.call_args_list
        assert first == second
        assert first.args == ("POST", "/emails")
        opaque = first.kwargs["headers"]["Idempotency-Key"]
        assert len(opaque) == 64 and reference not in opaque
        assert opaque != third.kwargs["headers"]["Idempotency-Key"]
        payload = json.loads(first.kwargs["body"])
        assert payload["from"] == "OPV AI Connect <noreply@opvaiconnect.com>"
        assert payload["to"] == ["customer@example.org"]
        assert code not in payload["subject"]
        for kind in ("html", "text"):
            content = payload[kind]
            assert (
                code in content
                and context.expires_at.strftime("%Y-%m-%d %H:%M:%S UTC") in content
            )
            assert not any(
                s in content.lower()
                for s in ("http:", "https:", "src=", "href=", "<img", "url(")
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "address",
    [
        "other@example.org",
        "customer+other@example.org",
        "two@example.org,other@example.org",
        "bare",
        " user@example.org",
        "a@invalid",
        "x@example.org\r\nBcc: b@example.org",
        "Name <a@example.org>",
    ],
)
async def test_bad_recipient_never_connects(address: str) -> None:
    with (
        patch("app.integrations.resend.HTTPSConnection") as https,
        pytest.raises(DeliveryFailure) as error,
    ):
        await _provider().send(
            address,
            "0" * 6,
            idempotency_key=secrets.token_urlsafe(24),
            context=_context(),
        )
    assert error.value.outcome is DeliveryOutcome.PERMANENT
    https.assert_not_called()


@pytest.mark.asyncio
async def test_expiration_retention_and_content_validation() -> None:
    now = utc_now()
    purpose = OtpPurpose.LOGIN_EMAIL
    with patch("app.integrations.resend.HTTPSConnection") as https:
        for context in [
            None,
            _context(OtpPurpose.LOGIN_PHONE),
            EmailOtpContext(purpose, now - timedelta(seconds=60), now),
            EmailOtpContext(purpose, now, now + timedelta(hours=24)),
        ]:
            with pytest.raises(DeliveryFailure):
                await _provider().send(
                    "a@example.org",
                    "0" * 6,
                    idempotency_key=secrets.token_urlsafe(24),
                    context=context,
                )
        with pytest.raises(DeliveryFailure):
            await _provider().send(
                "a@example.org",
                "<html>",
                idempotency_key=secrets.token_urlsafe(24),
                context=_context(),
            )
        https.assert_not_called()
        with (
            patch(
                "app.integrations.resend.utc_now",
                side_effect=[now, now + timedelta(hours=1)],
            ),
            pytest.raises(DeliveryFailure),
        ):
            await _provider().send(
                "a@example.org",
                "0" * 6,
                idempotency_key=secrets.token_urlsafe(24),
                context=_context(),
            )
        https.return_value.request.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "raw", "expected"),
    [
        (401, b"", DeliveryOutcome.CONFIGURATION),
        (403, b"", DeliveryOutcome.CONFIGURATION),
        (307, b"", DeliveryOutcome.CONFIGURATION),
        (302, b"", DeliveryOutcome.CONFIGURATION),
        (422, b"", DeliveryOutcome.PERMANENT),
        (429, b"", DeliveryOutcome.RETRYABLE),
        (429, b'{"name":"daily_quota_exceeded"}', DeliveryOutcome.CONFIGURATION),
        (409, b'{"name":"concurrent_idempotent_requests"}', DeliveryOutcome.RETRYABLE),
        (409, b'{"name":"invalid_idempotent_request"}', DeliveryOutcome.PERMANENT),
        (500, b"", DeliveryOutcome.RETRYABLE),
        (503, b"", DeliveryOutcome.RETRYABLE),
        (408, b"", DeliveryOutcome.AMBIGUOUS),
        (200, b"bad", DeliveryOutcome.AMBIGUOUS),
        (200, b'{"id":"invalid"}', DeliveryOutcome.AMBIGUOUS),
        (200, b"{}", DeliveryOutcome.AMBIGUOUS),
        (200, b" " * 8193, DeliveryOutcome.AMBIGUOUS),
    ],
)
async def test_errors_never_redirect_or_resubmit(
    status: int, raw: bytes, expected: DeliveryOutcome
) -> None:
    with patch("app.integrations.resend.HTTPSConnection") as https:
        conn = https.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = status
        response.read.return_value = raw
        outcome = await submit(
            _provider().send(
                "a@example.org",
                "0" * 6,
                idempotency_key=secrets.token_urlsafe(24),
                context=_context(),
            ),
            sms=False,
        )
        assert outcome is expected
        https.assert_called_once()
        conn.request.assert_called_once()
        conn.close.assert_called_once()


@pytest.mark.asyncio
async def test_redaction_and_timeout(caplog: pytest.LogCaptureFixture) -> None:
    key = _credential()
    code = f"{secrets.randbelow(1000000):06d}"
    recipient = "customer@example.org"
    provider = ResendEmailOtpProvider(
        ResendTransport(key, timeout=2, allowed_recipients=(recipient,))
    )
    with patch("app.integrations.resend.HTTPSConnection") as https:
        https.return_value.request.side_effect = TimeoutError(
            key.get_secret_value(), code, recipient
        )
        with pytest.raises(DeliveryFailure) as error:
            await provider.send(
                recipient,
                code,
                idempotency_key=secrets.token_urlsafe(24),
                context=_context(),
            )
        assert error.value.outcome is DeliveryOutcome.AMBIGUOUS
        assert error.value.__context__ is None
        for value in (key.get_secret_value(), code, recipient):
            assert value not in caplog.text + repr(error.value)
        https.return_value.connect.side_effect = ssl.SSLCertVerificationError()
        with pytest.raises(DeliveryFailure) as error:
            await provider.send(
                recipient,
                code,
                idempotency_key=secrets.token_urlsafe(24),
                context=_context(),
            )
        assert error.value.outcome is DeliveryOutcome.CONFIGURATION


@pytest.mark.asyncio
async def test_smtp_and_mock_with_context() -> None:
    mock = MockOtpProvider()
    smtp = SmtpEmailOtpProvider(
        host="example.invalid",
        port=587,
        sender=RESEND_ADDRESS,
        username=None,
        password=None,
    )
    with patch("app.integrations.otp.providers.smtplib.SMTP") as client:
        for provider in (mock, smtp):
            await provider.send(
                "a@example.org",
                "0" * 6,
                idempotency_key="synthetic",
                context=_context(),
            )
        client.return_value.__enter__.return_value.starttls.assert_called_once()
        client.return_value.__enter__.return_value.send_message.assert_called_once()
    assert len(mock.deliveries) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("selection", ["", "invalid", "x" * 65])
async def test_pilot_requires_explicit_challenge_before_db(
    selection: str,
) -> None:
    from cryptography.fernet import Fernet

    from scripts.auth_delivery_worker import run_worker

    settings = _worker(
        auth_enabled=True,
        mongodb_enabled=True,
        AUTH_WORKER_MONGODB_URI="mongodb://localhost:27017",
        auth_jwt_secret=SecretStr("j" * 40),
        auth_otp_secret=SecretStr("o" * 40),
        auth_delivery_encryption_key=SecretStr(Fernet.generate_key().decode()),
    )
    with (
        patch("scripts.auth_delivery_worker.MongoDatabase") as mongo,
        pytest.raises(SystemExit, match="valid challenge"),
    ):
        await run_worker(settings, resend_challenge_id=selection)
    mongo.assert_not_called()


@pytest.mark.asyncio
async def test_pilot_stops_after_one_selected_job() -> None:
    from unittest.mock import AsyncMock

    from cryptography.fernet import Fernet

    from scripts.auth_delivery_worker import run_worker

    settings = _worker(
        auth_enabled=True,
        auth_jwt_secret=SecretStr("j" * 40),
        auth_otp_secret=SecretStr("o" * 40),
        auth_delivery_encryption_key=SecretStr(Fernet.generate_key().decode()),
        mongodb_enabled=True,
        AUTH_WORKER_MONGODB_URI="mongodb://localhost:27017",
    )
    target = secrets.token_urlsafe(24)
    with (
        patch("scripts.auth_delivery_worker.MongoDatabase") as mongo,
        patch("scripts.auth_delivery_worker.AuthOtpDeliveryWorker") as worker,
    ):
        mongo.return_value.connect = AsyncMock(return_value=True)
        mongo.return_value.close = AsyncMock()
        worker.return_value.process_resend_once = AsyncMock(return_value=True)
        await run_worker(settings, resend_challenge_id=target)
        worker.return_value.process_resend_once.assert_awaited_once_with(target)
        worker.return_value.run_forever.assert_not_called()
        mongo.return_value.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_resend_process_once_claims_email_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker

    delivery = object()
    worker = AuthOtpDeliveryWorker.__new__(AuthOtpDeliveryWorker)
    worker._settings = _worker(auth_sms_provider="disabled")
    worker._outbox = AsyncMock()
    claim_next = AsyncMock(return_value=delivery)
    process_claim = AsyncMock(return_value=True)
    monkeypatch.setattr(worker._outbox, "claim_next", claim_next)
    monkeypatch.setattr(worker, "_process_claim", process_claim)

    assert await worker.process_once()
    claim_next.assert_awaited_once_with(
        lease_seconds=60,
        email_only=True,
    )
    process_claim.assert_awaited_once_with(delivery)


@pytest.mark.asyncio
async def test_continuous_resend_worker_polls_email_only() -> None:
    from cryptography.fernet import Fernet

    from scripts.auth_delivery_worker import run_worker

    settings = _worker(
        auth_enabled=True,
        auth_jwt_secret=SecretStr("j" * 40),
        auth_otp_secret=SecretStr("o" * 40),
        auth_delivery_encryption_key=SecretStr(Fernet.generate_key().decode()),
        mongodb_enabled=True,
        AUTH_WORKER_MONGODB_URI="mongodb://localhost:27017",
    )
    with (
        patch("scripts.auth_delivery_worker.MongoDatabase") as mongo,
        patch("scripts.auth_delivery_worker.AuthOtpDeliveryWorker") as worker,
    ):
        mongo.return_value.connect = AsyncMock(return_value=True)
        mongo.return_value.close = AsyncMock()
        run_forever = AsyncMock()
        worker.return_value.run_forever = run_forever
        await run_worker(settings)
        run_forever.assert_awaited_once()
        worker.return_value.process_resend_once.assert_not_called()
        worker.return_value.process_once.assert_not_called()
        mongo.return_value.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_worker_check_connects_without_polling_or_delivery() -> None:
    from unittest.mock import AsyncMock

    from cryptography.fernet import Fernet

    from scripts.auth_delivery_worker import run_worker

    settings = _worker(
        auth_email_provider="mock",
        auth_sms_provider="disabled",
        auth_enabled=True,
        auth_jwt_secret=SecretStr("j" * 40),
        auth_otp_secret=SecretStr("o" * 40),
        auth_delivery_encryption_key=SecretStr(Fernet.generate_key().decode()),
        mongodb_enabled=True,
        AUTH_WORKER_MONGODB_URI="mongodb://worker:placeholder@localhost:27017",
    )
    with (
        patch("scripts.auth_delivery_worker.MongoDatabase") as mongo,
        patch("scripts.auth_delivery_worker.AuthOtpDeliveryWorker") as worker,
    ):
        mongo.return_value.connect = AsyncMock(return_value=True)
        mongo.return_value.close = AsyncMock()
        await run_worker(settings, check_only=True)
        worker.assert_called_once()
        worker.return_value.process_once.assert_not_called()
        worker.return_value.process_resend_once.assert_not_called()
        worker.return_value.run_forever.assert_not_called()
        mongo.return_value.close.assert_awaited_once()
