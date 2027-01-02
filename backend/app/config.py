"""Application configuration and logging setup."""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = BACKEND_DIR / ".env"
RESEND_FROM_ADDRESS = "noreply@opvaiconnect.com"


class Settings(BaseSettings):
    """Single unified configuration loaded from backend/.env and environment."""

    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "OPV AI Connect"
    app_version: str = "2.0.0"
    environment: Literal["development", "testing", "production"] = "development"
    debug: bool = False
    api_prefix: str = "/api/v1"
    cors_origins: tuple[str, ...] = ("http://localhost:3000", "http://127.0.0.1:3000")
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)

    # MongoDB
    mongodb_enabled: bool = True
    mongodb_uri: SecretStr | None = None
    auth_worker_mongodb_uri: SecretStr | None = None
    mongodb_database: str = "opv_ai_connect_auth_dev"
    mongodb_max_pool_size: int = Field(default=10, ge=1, le=100)
    mongodb_min_pool_size: int = Field(default=0, ge=0, le=50)
    mongodb_wait_queue_timeout_ms: int = Field(default=5000, ge=500, le=60000)
    mongodb_server_selection_timeout_ms: int = Field(default=5000, ge=500, le=60000)
    mongodb_connect_timeout_ms: int = Field(default=5000, ge=500, le=60000)
    mongodb_socket_timeout_ms: int = Field(default=10000, ge=1000, le=120000)

    # Auth & Security
    auth_enabled: bool = True
    auth_jwt_secret: SecretStr | None = None
    auth_otp_secret: SecretStr | None = None
    auth_delivery_encryption_key: SecretStr | None = None
    auth_jwt_issuer: str = "opv-ai-connect"
    auth_jwt_audience: str = "opv-ai-connect-api"
    auth_access_token_minutes: int = Field(default=10, ge=1, le=60)
    auth_refresh_token_days: int = Field(default=14, ge=1, le=90)
    auth_registration_token_minutes: int = Field(default=30, ge=5, le=120)
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_cookie_secure: bool | None = None
    auth_terms_version: str = "2026-01"
    auth_otp_ttl_seconds: int = Field(default=300, ge=60, le=900)
    auth_otp_max_attempts: int = Field(default=5, ge=1, le=10)
    auth_otp_resend_cooldown_seconds: int = Field(default=60, ge=5, le=300)
    auth_step_up_max_age_minutes: int = Field(default=15, ge=1, le=60)
    auth_rate_limit_window_seconds: int = Field(default=900, ge=60, le=3600)
    auth_rate_limit_identity_max: int = Field(default=5, ge=1, le=100)
    auth_rate_limit_ip_max: int = Field(default=20, ge=1, le=500)

    # Communication & Worker
    communication_worker_enabled: bool = True
    auth_email_provider: Literal["disabled", "mock", "resend"] = "disabled"
    auth_sms_provider: Literal["disabled", "mock", "2factor"] = "disabled"
    auth_email_from: str = RESEND_FROM_ADDRESS
    transactional_support_email: str | None = "support@opvaiconnect.com"
    resend_api_key: SecretStr | None = None
    resend_allowed_recipients: tuple[str, ...] = ()
    resend_timeout_seconds: float = Field(default=10.0, ge=1.0, le=15.0)
    twofactor_api_key: SecretStr | None = None
    twofactor_template_name: str | None = None
    twofactor_allowed_numbers: tuple[str, ...] = ()
    twofactor_timeout_seconds: float = Field(default=10.0, ge=1.0, le=15.0)
    auth_sms_allowed_countries: tuple[str, ...] = ("IN",)
    auth_sms_circuit_breaker_enabled: bool = True
    auth_delivery_max_attempts: int = Field(default=5, ge=1, le=10)
    auth_delivery_poll_interval_seconds: float = Field(default=1.0, ge=0.2, le=30.0)

    # AI Intelligence Engine
    ai_runtime_enabled: bool = False
    ai_llm_provider: Literal["openai", "gemini", "mock"] = "openai"
    ai_llm_model: str = "gpt-4o"
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    ai_request_timeout_seconds: float = Field(default=30.0, ge=5.0, le=120.0)
    ai_max_output_tokens: int = Field(default=800, ge=64, le=4096)
    ai_max_tool_rounds: int = Field(default=3, ge=1, le=5)
    ai_max_history_messages: int = Field(default=16, ge=2, le=40)
    ai_max_concurrent_executions: int = Field(default=10, ge=1, le=100)
    ai_rate_limit_window_seconds: int = Field(default=900, ge=60, le=3600)
    ai_rate_limit_workspace_max: int = Field(default=60, ge=1, le=1000)

    @property
    def cookie_secure(self) -> bool:
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure
        return self.environment == "production"

    @model_validator(mode="after")
    def _validate_configuration(self) -> Settings:
        if self.mongodb_enabled and self.mongodb_uri is None:
            raise ValueError("MONGODB_URI is required when MONGODB_ENABLED=true")
        if self.auth_enabled:
            if (
                self.auth_jwt_secret is None
                or len(self.auth_jwt_secret.get_secret_value()) < 32
            ):
                raise ValueError("AUTH_JWT_SECRET must be at least 32 characters")
            if (
                self.auth_otp_secret is None
                or len(self.auth_otp_secret.get_secret_value()) < 32
            ):
                raise ValueError("AUTH_OTP_SECRET must be at least 32 characters")
            if self.auth_delivery_encryption_key is None:
                raise ValueError("AUTH_DELIVERY_ENCRYPTION_KEY is required")
            try:
                Fernet(self.auth_delivery_encryption_key.get_secret_value().encode())
            except Exception as exc:
                raise ValueError(
                    "AUTH_DELIVERY_ENCRYPTION_KEY must be a valid Fernet key"
                ) from exc
        if self.auth_email_provider == "resend" and self.communication_worker_enabled:
            if self.resend_api_key is None:
                raise ValueError(
                    "RESEND_API_KEY is required when AUTH_EMAIL_PROVIDER=resend"
                )
        if self.auth_sms_provider == "2factor" and self.communication_worker_enabled:
            if self.twofactor_api_key is None or not self.twofactor_template_name:
                raise ValueError(
                    "TWOFACTOR_API_KEY and TWOFACTOR_TEMPLATE_NAME are required "
                    "when AUTH_SMS_PROVIDER=2factor"
                )
        if self.ai_runtime_enabled and self.ai_llm_provider == "openai":
            if self.openai_api_key is None:
                raise ValueError(
                    "OPENAI_API_KEY is required when AI_RUNTIME_ENABLED=true "
                    "and AI_LLM_PROVIDER=openai"
                )
        if self.ai_runtime_enabled and self.ai_llm_provider == "gemini":
            if self.gemini_api_key is None:
                raise ValueError(
                    "GEMINI_API_KEY is required when AI_RUNTIME_ENABLED=true "
                    "and AI_LLM_PROVIDER=gemini"
                )
            if not self.ai_llm_model.strip():
                raise ValueError(
                    "AI_LLM_MODEL is required when AI_RUNTIME_ENABLED=true "
                    "and AI_LLM_PROVIDER=gemini"
                )
        return self


_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._-]+", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(r"(/API/V1/)[^/\s]+(/SMS/[^/\s]+/)[^/\s]+"),
        r"\1[REDACTED]\2[REDACTED]",
    ),
    (re.compile(r"(re_[A-Za-z0-9_]{8,})"), "[REDACTED_RESEND_KEY]"),
    (re.compile(r"(AIza[0-9A-Za-z_-]{20,})"), "[REDACTED_GEMINI_KEY]"),
    (
        re.compile(r"(x-goog-api-key\s*[:=]\s*)\S+", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"\b(code|otp|token|secret|password)\s*[:=]\s*\S+", re.IGNORECASE),
        r"\1=[REDACTED]",
    ),
)


class _RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        for pattern, replacement in _REDACT_PATTERNS:
            message = pattern.sub(replacement, message)
        record.msg = message
        record.args = ()
        return True


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root.handlers:
        stream_handler: logging.Handler = logging.StreamHandler()
        stream_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        stream_handler.addFilter(_RedactingFilter())
        root.addHandler(stream_handler)
    else:
        for handler in root.handlers:
            handler.addFilter(_RedactingFilter())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
