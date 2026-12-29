import ipaddress
import re
from typing import Literal, Self
from urllib.parse import parse_qsl, urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, HttpUrl, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.db.fields import EmailAddress


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", frozen=True
    )
    app_name: str = Field(default="OPV AI Connect", min_length=1)
    app_version: str = Field(default="0.1.0", min_length=1)
    environment: Literal["development", "testing", "staging", "production"] = (
        "development"
    )
    debug: bool = False
    api_prefix: str = Field(default="/api/v1", pattern=r"^(/[a-zA-Z0-9_-]+)*/v1$")
    cors_origins: tuple[str, ...] = ()
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=8000, ge=1, le=65535)
    mongodb_enabled: bool = False
    mongodb_uri: SecretStr | None = None
    mongodb_database: str = Field(default="opv_ai_connect_dev", min_length=1)
    mongodb_max_pool_size: int = Field(default=10, ge=1)
    mongodb_min_pool_size: int = Field(default=0, ge=0)
    mongodb_wait_queue_timeout_ms: int = Field(default=5000, ge=1, le=60000)
    mongodb_server_selection_timeout_ms: int = Field(default=5000, ge=1)
    mongodb_connect_timeout_ms: int = Field(default=5000, ge=1)
    mongodb_socket_timeout_ms: int = Field(default=10000, ge=1)
    auth_enabled: bool = False
    auth_jwt_secret: SecretStr | None = None
    auth_otp_secret: SecretStr | None = None
    auth_delivery_encryption_key: SecretStr | None = None
    auth_terms_version: str = Field(default="2026-01", min_length=1, max_length=32)
    auth_jwt_issuer: str = "opv-ai-connect"
    auth_jwt_audience: str = "opv-ai-connect-api"
    auth_access_token_minutes: int = Field(default=10, ge=1, le=60)
    auth_refresh_token_days: int = Field(default=14, ge=1, le=90)
    auth_idle_session_minutes: int = Field(default=60, ge=5, le=1440)
    auth_login_history_days: int = Field(default=365, ge=1, le=3650)
    auth_cookie_samesite: Literal["strict", "lax", "none"] = "strict"
    auth_otp_ttl_seconds: int = Field(default=300, ge=60, le=900)
    auth_otp_max_attempts: int = Field(default=5, ge=1, le=10)
    auth_otp_resend_cooldown_seconds: int = Field(default=60, ge=30, le=600)
    auth_email_provider: Literal["disabled", "smtp", "mock"] = "disabled"
    auth_sms_provider: Literal["disabled", "http", "mock"] = "disabled"
    auth_smtp_host: str | None = None
    auth_smtp_port: int = Field(default=587, ge=1, le=65535)
    auth_smtp_username: str | None = None
    auth_smtp_password: SecretStr | None = None
    auth_email_from: EmailAddress | None = None
    auth_sms_url: HttpUrl | None = None
    auth_sms_token: SecretStr | None = None
    auth_sms_sender: str | None = None
    auth_rate_limit_window_seconds: int = Field(default=900, ge=60, le=3600)
    auth_rate_limit_identity_max: int = Field(default=5, ge=1, le=100)
    auth_rate_limit_ip_max: int = Field(default=20, ge=1, le=1000)
    auth_audit_rate_limit_max_per_window: int = Field(default=5, ge=1, le=100)
    auth_sms_hourly_destination_max: int = Field(default=5, ge=1, le=100)
    auth_sms_daily_destination_max: int = Field(default=10, ge=1, le=500)
    auth_sms_hourly_account_max: int = Field(default=10, ge=1, le=200)
    auth_sms_daily_account_max: int = Field(default=20, ge=1, le=1000)
    auth_sms_global_hourly_max: int = Field(default=500, ge=1, le=100000)
    auth_sms_global_daily_max: int = Field(default=2000, ge=1, le=500000)
    auth_sms_allowed_countries: tuple[str, ...] = ()
    auth_sms_circuit_breaker_enabled: bool = True
    auth_delivery_max_attempts: int = Field(default=5, ge=1, le=10)
    auth_delivery_poll_interval_seconds: int = Field(default=1, ge=1, le=30)

    @field_validator("auth_sms_allowed_countries")
    @classmethod
    def validate_sms_allowed_countries(
        cls, countries: tuple[str, ...]
    ) -> tuple[str, ...]:
        normalized: list[str] = []
        for country in countries:
            code = country.strip().upper()
            if len(code) != 2 or not code.isalpha():
                raise ValueError(
                    "AUTH_SMS_ALLOWED_COUNTRIES entries must be ISO alpha-2 codes"
                )
            if code not in normalized:
                normalized.append(code)
        return tuple(normalized)

    @field_validator("auth_delivery_encryption_key")
    @classmethod
    def validate_delivery_encryption_key(
        cls, key: SecretStr | None
    ) -> SecretStr | None:
        if key is not None:
            try:
                Fernet(key.get_secret_value().encode("ascii"))
            except (UnicodeEncodeError, ValueError):
                raise ValueError(
                    "AUTH_DELIVERY_ENCRYPTION_KEY must be a valid Fernet key"
                ) from None
        return key

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        for origin in origins:
            url = HttpUrl(origin)
            if (
                "*" in origin
                or url.username
                or url.password
                or url.path != "/"
                or str(url) != origin + "/"
            ):
                raise ValueError(
                    "Use canonical HTTP(S) origins without trailing slashes"
                )
        return origins

    @field_validator("auth_sms_url")
    @classmethod
    def require_secure_sms_url(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url is not None and (
            url.scheme != "https"
            or url.username is not None
            or url.password is not None
            or url.fragment
        ):
            raise ValueError(
                "AUTH_SMS_URL must use HTTPS and contain no credentials or fragment"
            )
        return url

    @field_validator("mongodb_database")
    @classmethod
    def validate_mongodb_database(cls, database: str) -> str:
        if len(database) > 63 or any(char in database for char in '/\\. "$\0'):
            raise ValueError("MONGODB_DATABASE contains an invalid character")
        return database

    @model_validator(mode="after")
    def restrict_debug(self) -> Self:
        if self.environment == "production" and self.debug:
            raise ValueError("Production requires DEBUG=false")
        if self.environment in ("staging", "production") and (
            self.auth_email_provider == "mock" or self.auth_sms_provider == "mock"
        ):
            raise ValueError(
                "Mock authentication providers are not allowed in staging or production"
            )
        if self.mongodb_min_pool_size > self.mongodb_max_pool_size:
            raise ValueError(
                "MONGODB_MIN_POOL_SIZE cannot exceed MONGODB_MAX_POOL_SIZE"
            )
        if self.auth_enabled:
            for name, secret in (
                ("AUTH_JWT_SECRET", self.auth_jwt_secret),
                ("AUTH_OTP_SECRET", self.auth_otp_secret),
            ):
                if secret is None or len(secret.get_secret_value()) < 32:
                    raise ValueError(f"{name} must contain at least 32 characters")
            if self.auth_delivery_encryption_key is None:
                raise ValueError(
                    "AUTH_DELIVERY_ENCRYPTION_KEY is required when "
                    "authentication is enabled"
                )
            if self.auth_email_provider == "smtp" and (
                not self.auth_smtp_host or not self.auth_email_from
            ):
                raise ValueError("SMTP host and sender are required")
            if self.environment == "production" and (
                self.auth_email_provider == "smtp"
                and (not self.auth_smtp_username or self.auth_smtp_password is None)
            ):
                raise ValueError(
                    "Production SMTP authentication credentials are required"
                )
            if self.auth_sms_provider == "http" and (
                self.auth_sms_url is None
                or self.auth_sms_token is None
                or not self.auth_sms_sender
            ):
                raise ValueError("SMS URL, token and sender are required")
            if self.environment == "production" and (
                self.auth_email_provider == "disabled"
                or self.auth_sms_provider == "disabled"
            ):
                raise ValueError(
                    "Production auth requires configured email and SMS providers"
                )
            if (
                self.auth_jwt_secret is not None
                and self.auth_otp_secret is not None
                and self.auth_jwt_secret.get_secret_value()
                == self.auth_otp_secret.get_secret_value()
            ):
                raise ValueError("JWT and OTP secrets must be different")
            if self.environment == "production" and not self.mongodb_enabled:
                raise ValueError("Production authentication requires MongoDB")
            if self.environment == "production" and not self.cors_origins:
                raise ValueError(
                    "Production authentication requires explicit CORS origins"
                )
        if self.mongodb_enabled:
            if self.mongodb_uri is None:
                raise ValueError("MONGODB_URI is required when MONGODB_ENABLED=true")
            if not self._valid_mongodb_uri(self.mongodb_uri.get_secret_value()):
                raise ValueError("MONGODB_URI must be a valid MongoDB URI")
        return self

    @staticmethod
    def _valid_mongodb_uri(uri: str) -> bool:
        if (
            not uri
            or any(char.isspace() for char in uri)
            or "\0" in uri
            or re.search(r"%(?![0-9A-Fa-f]{2})", uri) is not None
        ):
            return False
        try:
            parsed = urlsplit(uri)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            return False
        if (
            parsed.scheme not in ("mongodb", "mongodb+srv")
            or not parsed.netloc
            or hostname is None
            or parsed.fragment
            or parsed.path.count("/") > 1
        ):
            return False
        try:
            ipaddress.ip_address(hostname)
            is_ip_address = True
        except ValueError:
            is_ip_address = False
        if not is_ip_address and any(
            not label
            or len(label) > 63
            or label.startswith("-")
            or label.endswith("-")
            or re.fullmatch(r"[A-Za-z0-9-]+", label) is None
            for label in hostname.rstrip(".").split(".")
        ):
            return False
        if parsed.scheme == "mongodb+srv" and (
            is_ip_address or port is not None or "," in parsed.netloc
        ):
            return False
        for name, value in parse_qsl(parsed.query):
            option = name.lower()
            value = value.lower()
            if option in {
                "tlsinsecure",
                "tlsallowinvalidcertificates",
                "tlsallowinvalidhostnames",
            } and value in {"true", "1", "yes"}:
                return False
            if option in {"tls", "ssl"} and value in {"false", "0", "no"}:
                return False
        return True


class AuthWorkerSettings(Settings):
    model_config = SettingsConfigDict(
        env_file=".env.worker",
        env_file_encoding="utf-8",
        frozen=True,
    )
    mongodb_uri: SecretStr | None = Field(
        default=None,
        validation_alias="AUTH_WORKER_MONGODB_URI",
    )


class InvitationWorkerSettings(Settings):
    model_config = SettingsConfigDict(
        env_file=".env.invitation-worker", env_file_encoding="utf-8", frozen=True
    )
    mongodb_uri: SecretStr | None = Field(
        default=None, validation_alias="INVITATION_WORKER_MONGODB_URI"
    )


class MigrationSettings(Settings):
    model_config = SettingsConfigDict(
        env_file=".env.migration",
        env_file_encoding="utf-8",
        frozen=True,
    )
    mongodb_uri: SecretStr | None = Field(
        default=None,
        validation_alias="MONGODB_MIGRATION_URI",
    )


class RehearsalMigrationSettings(Settings):
    model_config = SettingsConfigDict(
        env_file=".env.migration.rehearsal",
        env_file_encoding="utf-8",
        frozen=True,
    )
    mongodb_uri: SecretStr | None = Field(
        default=None,
        validation_alias="REHEARSAL_MIGRATION_MONGODB_URI",
    )


class RegistrationCleanupSettings(Settings):
    model_config = SettingsConfigDict(
        env_file=".env.cleanup",
        env_file_encoding="utf-8",
        frozen=True,
    )
    mongodb_uri: SecretStr | None = Field(
        default=None,
        validation_alias="REGISTRATION_CLEANUP_MONGODB_URI",
    )
