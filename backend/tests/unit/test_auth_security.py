"""Unit tests for auth normalization, cryptography, and provider contracts."""

from __future__ import annotations

from datetime import timedelta

import pytest
from cryptography.fernet import Fernet

from app.auth.models import (
    OtpPurpose,
    normalize_country_code,
    normalize_email,
    normalize_phone_number,
    normalize_website,
    validate_otp_code,
)
from app.auth.security import (
    CryptoBox,
    csrf_token_for_refresh,
    decode_access_token,
    generate_otp_code,
    issue_access_token,
    otp_code_hmac,
)
from app.communication.email import DeliveryError, ResendEmailSender
from app.communication.sms import TwoFactorSmsSender
from app.communication.templates.email import (
    render_otp_email,
    render_security_notice_email,
)
from app.config import Settings
from app.database import utc_now


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,
        mongodb_enabled=False,
        auth_jwt_secret="j" * 40,
        auth_otp_secret="o" * 40,
        auth_delivery_encryption_key=Fernet.generate_key().decode(),
        communication_worker_enabled=False,
    )


def test_normalization_helpers() -> None:
    assert normalize_email("  Alice@Example.COM ") == "alice@example.com"
    with pytest.raises(ValueError):
        normalize_email("not-an-email")

    assert normalize_country_code("in") == "IN"
    with pytest.raises(ValueError):
        normalize_country_code("ZZ")

    assert normalize_website("https://opvaiconnect.com") == "https://opvaiconnect.com"
    with pytest.raises(ValueError):
        normalize_website("javascript:alert(1)")

    assert normalize_phone_number("9876543210", "IN") == "+919876543210"
    assert normalize_phone_number("+447400123456", "GB") == "+447400123456"
    with pytest.raises(ValueError):
        normalize_phone_number("9876543210", "US")

    assert validate_otp_code(" 042918 ") == "042918"
    with pytest.raises(ValueError):
        validate_otp_code("12ab")


def test_crypto_and_jwt_roundtrip() -> None:
    settings = _test_settings()
    assert settings.auth_delivery_encryption_key is not None
    box = CryptoBox(settings.auth_delivery_encryption_key.get_secret_value())
    encrypted = box.encrypt_json({"recipient": "a@b.com", "code": "123456"})
    assert "123456" not in encrypted
    assert box.decrypt_json(encrypted) == {"recipient": "a@b.com", "code": "123456"}

    code = generate_otp_code()
    assert len(code) == 6 and code.isdigit()
    digest = otp_code_hmac("o" * 40, "ch-1", "id-1", code)
    assert digest == otp_code_hmac("o" * 40, "ch-1", "id-1", code)
    assert digest != otp_code_hmac("o" * 40, "ch-2", "id-1", code)

    token, ttl = issue_access_token(settings, user_id="u-1", session_id="s-1")
    assert ttl == 600
    claims = decode_access_token(settings, token)
    assert claims["sub"] == "u-1"
    assert claims["sid"] == "s-1"

    csrf = csrf_token_for_refresh("j" * 40, "refresh-abc")
    assert csrf == csrf_token_for_refresh("j" * 40, "refresh-abc")
    assert csrf != csrf_token_for_refresh("j" * 40, "refresh-xyz")


def test_email_templates_render_cleanly() -> None:
    exp = utc_now() + timedelta(minutes=5)
    otp_mail = render_otp_email(
        purpose=OtpPurpose.REGISTRATION_EMAIL,
        code="654321",
        expires_at=exp,
        support_email="support@opvaiconnect.com",
    )
    assert "654321" in otp_mail.text
    assert "654321" in otp_mail.html
    assert "mailto:" not in otp_mail.html

    notice = render_security_notice_email(
        event="mobile_changed",
        support_email="support@opvaiconnect.com",
    )
    assert "mobile number" in notice.text.lower()
    assert "mailto:support@opvaiconnect.com" in notice.html


@pytest.mark.asyncio
async def test_provider_guards() -> None:
    resend = ResendEmailSender(
        api_key="re_test_key",
        allowed_recipients=("allowed@example.com",),
    )
    with pytest.raises(DeliveryError) as exc_info:
        await resend.send(
            recipient="blocked@example.com",
            subject="Code",
            text="123456",
            html="<p>123456</p>",
            idempotency_key="k1",
            expires_at=utc_now() + timedelta(minutes=5),
        )
    assert not exc_info.value.retryable

    sms = TwoFactorSmsSender(
        api_key="tf_secret",
        template_name="OPV_PORTAL",
        allowed_numbers=("+919876543210",),
    )
    with pytest.raises(DeliveryError) as sms_exc:
        await sms.send(
            destination="+919999999999",
            code="123456",
            idempotency_key="k2",
        )
    assert not sms_exc.value.retryable
    assert "tf_secret" not in str(sms_exc.value)
