from app.core.config import Settings
from app.integrations.otp.providers import (
    EmailOtpProvider,
    HttpSmsOtpProvider,
    MockOtpProvider,
    SmsOtpProvider,
    SmtpEmailOtpProvider,
)


def build_email_provider(settings: Settings) -> EmailOtpProvider | None:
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
        )
    return None


def build_sms_provider(settings: Settings) -> SmsOtpProvider | None:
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
