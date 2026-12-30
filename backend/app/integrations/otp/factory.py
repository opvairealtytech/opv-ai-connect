from app.core.config import AuthWorkerSettings, Settings
from app.integrations.otp.providers import (
    EmailOtpProvider,
    HttpSmsOtpProvider,
    MockOtpProvider,
    SmsOtpProvider,
    SmtpEmailOtpProvider,
)
from app.integrations.otp.resend import ResendEmailOtpProvider
from app.integrations.otp.twofactor import TwoFactorSmsOtpProvider
from app.integrations.otp.twofactor_custom_live import (
    TwoFactorCustomLiveSmsOtpProvider,
)
from app.integrations.otp.twofactor_live import TwoFactorLiveSmsOtpProvider
from app.integrations.resend import ResendTransport


def build_email_provider(settings: Settings) -> EmailOtpProvider | None:
    if settings.auth_email_provider == "resend":
        if not isinstance(settings, AuthWorkerSettings):
            return None
        if settings.resend_api_key is None:
            raise ValueError("Missing Resend worker credential")
        return ResendEmailOtpProvider(
            ResendTransport(
                settings.resend_api_key,
                timeout=settings.resend_timeout_seconds,
                allowed_recipients=settings.resend_allowed_recipients,
            ),
            support_email=settings.transactional_support_email,
        )
    if settings.auth_email_provider == "mock":
        return MockOtpProvider()
    if settings.auth_email_provider == "smtp":
        if settings.auth_smtp_host is None or settings.auth_email_from is None:
            return None
        return SmtpEmailOtpProvider(
            host=settings.auth_smtp_host,
            port=settings.auth_smtp_port,
            sender=settings.auth_email_from,
            username=settings.auth_smtp_username,
            password=settings.auth_smtp_password,
            support_email=settings.transactional_support_email,
        )
    return None


def build_sms_provider(settings: Settings) -> SmsOtpProvider | None:
    if settings.auth_sms_provider == "2factor_live":
        if not isinstance(settings, AuthWorkerSettings):
            return None
        return TwoFactorLiveSmsOtpProvider(settings)
    if settings.auth_sms_provider == "2factor_custom_live":
        if not isinstance(settings, AuthWorkerSettings):
            return None
        return TwoFactorCustomLiveSmsOtpProvider(settings)
    if settings.auth_sms_provider == "2factor":
        if not isinstance(settings, AuthWorkerSettings):
            return None
        return TwoFactorSmsOtpProvider(settings)
    if settings.auth_sms_provider == "mock":
        return MockOtpProvider()
    if settings.auth_sms_provider == "http":
        if (
            settings.auth_sms_url is None
            or settings.auth_sms_token is None
            or settings.auth_sms_sender is None
        ):
            return None
        return HttpSmsOtpProvider(
            endpoint=str(settings.auth_sms_url),
            token=settings.auth_sms_token,
            sender=settings.auth_sms_sender,
        )
    return None
