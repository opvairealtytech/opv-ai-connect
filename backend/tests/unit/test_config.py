import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import (
    AuthWorkerSettings,
    MigrationSettings,
    RehearsalMigrationSettings,
    Settings,
)

TEST_DELIVERY_KEY = Fernet.generate_key().decode("ascii")


def test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PORT", "8123")
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("CORS_ORIGINS", '["https://example.org"]')
    settings = Settings(_env_file=None, mongodb_enabled=False)
    assert settings.port == 8123
    assert settings.environment == "staging"
    assert settings.cors_origins == ("https://example.org",)


def test_production_debug() -> None:
    with pytest.raises(ValidationError, match="Production"):
        Settings(
            _env_file=None,
            environment="production",
            debug=True,
            mongodb_enabled=False,
        )


@pytest.mark.parametrize("origin", ["*", "https://*.test", "https://test/path", "null"])
def test_invalid_origin(origin: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cors_origins=(origin,), mongodb_enabled=False)


def test_mongodb_defaults() -> None:
    settings = Settings(_env_file=None, mongodb_enabled=False)
    assert settings.mongodb_enabled is False
    assert settings.mongodb_uri is None
    assert settings.mongodb_database == "opv_ai_connect_dev"
    assert settings.mongodb_max_pool_size == 10
    assert settings.mongodb_min_pool_size == 0
    assert settings.mongodb_wait_queue_timeout_ms == 5000
    assert settings.mongodb_server_selection_timeout_ms == 5000
    assert settings.mongodb_connect_timeout_ms == 5000
    assert settings.mongodb_socket_timeout_ms == 10000


def test_mongodb_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "MONGODB_ENABLED",
        "MONGODB_URI",
        "MONGODB_DATABASE",
        "MONGODB_MAX_POOL_SIZE",
        "MONGODB_MIN_POOL_SIZE",
        "MONGODB_WAIT_QUEUE_TIMEOUT_MS",
        "MONGODB_SERVER_SELECTION_TIMEOUT_MS",
        "MONGODB_CONNECT_TIMEOUT_MS",
        "MONGODB_SOCKET_TIMEOUT_MS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MONGODB_ENABLED", "true")
    monkeypatch.setenv("MONGODB_URI", "mongodb://user:placeholder@localhost:27017")
    monkeypatch.setenv("MONGODB_DATABASE", "test_database")
    monkeypatch.setenv("MONGODB_MAX_POOL_SIZE", "20")
    monkeypatch.setenv("MONGODB_WAIT_QUEUE_TIMEOUT_MS", "2500")
    settings = Settings(_env_file=None)
    assert settings.mongodb_enabled is True
    assert settings.mongodb_uri is not None
    assert settings.mongodb_database == "test_database"
    assert settings.mongodb_max_pool_size == 20
    assert settings.mongodb_wait_queue_timeout_ms == 2500


def test_mongodb_enabled_requires_uri() -> None:
    with pytest.raises(ValidationError, match="MONGODB_URI is required"):
        Settings(_env_file=None, mongodb_enabled=True)


@pytest.mark.parametrize(
    "uri",
    [
        "",
        "https://example.org",
        "mongodb://",
        "mongodb://localhost:not-a-port",
        "mongodb+srv://cluster.example.org:27017",
        "mongodb://user:bad%zz@localhost:27017",
        "mongodb://localhost:27017/?tlsInsecure=true",
        "mongodb://localhost:27017/?tlsAllowInvalidCertificates=true",
        "mongodb://localhost:27017/?tlsAllowInvalidHostnames=true",
        "mongodb://localhost:27017/?tls=false",
    ],
)
def test_mongodb_rejects_invalid_uri(uri: str) -> None:
    with pytest.raises(ValidationError, match="valid MongoDB URI"):
        Settings(_env_file=None, mongodb_enabled=True, mongodb_uri=uri)


def test_mongodb_uri_is_secret() -> None:
    secret = "mongodb://user:sensitive@localhost:27017"
    settings = Settings(
        _env_file=None,
        mongodb_enabled=True,
        mongodb_uri=secret,
    )
    assert settings.mongodb_uri is not None
    assert "sensitive" not in str(settings.mongodb_uri)
    assert "sensitive" not in repr(settings.mongodb_uri)


def test_invalid_mongodb_uri_error_redacts_credentials() -> None:
    uri = "mongodb://user:sensitive@localhost:not-a-port"
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, mongodb_enabled=True, mongodb_uri=uri)
    assert uri not in str(error.value)
    assert "sensitive" not in str(error.value)


def test_mongodb_srv_uri_is_validated_without_dns() -> None:
    settings = Settings(
        _env_file=None,
        mongodb_enabled=True,
        mongodb_uri="mongodb+srv://user:placeholder@cluster.example.org/test",
    )
    assert settings.mongodb_enabled


@pytest.mark.parametrize(
    ("settings_type", "uri_variable"),
    [
        (AuthWorkerSettings, "AUTH_WORKER_MONGODB_URI"),
        (MigrationSettings, "MONGODB_MIGRATION_URI"),
    ],
)
def test_process_specific_database_uri_does_not_fall_back_to_api_uri(
    monkeypatch: pytest.MonkeyPatch,
    settings_type: type[AuthWorkerSettings] | type[MigrationSettings],
    uri_variable: str,
) -> None:
    for name in (
        "MONGODB_URI",
        "AUTH_WORKER_MONGODB_URI",
        "MONGODB_MIGRATION_URI",
        "MONGODB_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MONGODB_ENABLED", "true")
    monkeypatch.setenv("MONGODB_URI", "mongodb://api:placeholder@localhost:27017")
    with pytest.raises(ValidationError, match="MONGODB_URI is required"):
        settings_type(_env_file=None)

    process_uri = "mongodb://process:placeholder@localhost:27017"
    monkeypatch.setenv(uri_variable, process_uri)
    settings = settings_type(_env_file=None)
    assert settings.mongodb_uri is not None
    assert settings.mongodb_uri.get_secret_value() == process_uri


def test_rehearsal_migration_uri_is_dedicated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "MONGODB_URI",
        "MONGODB_MIGRATION_URI",
        "REHEARSAL_MIGRATION_MONGODB_URI",
        "MONGODB_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MONGODB_ENABLED", "true")
    monkeypatch.setenv("MONGODB_URI", "mongodb://api:placeholder@localhost:27017")
    monkeypatch.setenv(
        "MONGODB_MIGRATION_URI",
        "mongodb://migration:placeholder@localhost:27017",
    )
    with pytest.raises(ValidationError, match="MONGODB_URI is required"):
        RehearsalMigrationSettings(_env_file=None)

    monkeypatch.setenv(
        "REHEARSAL_MIGRATION_MONGODB_URI",
        "mongodb://rehearsal:placeholder@localhost:27017",
    )
    settings = RehearsalMigrationSettings(_env_file=None)
    assert settings.mongodb_uri is not None
    assert (
        settings.mongodb_uri.get_secret_value()
        == "mongodb://rehearsal:placeholder@localhost:27017"
    )


def test_mongodb_pool_bounds() -> None:
    with pytest.raises(ValidationError, match="cannot exceed"):
        Settings(
            _env_file=None,
            mongodb_enabled=False,
            mongodb_min_pool_size=11,
            mongodb_max_pool_size=10,
        )


def test_auth_requires_independent_secrets_and_is_opt_in() -> None:
    defaults = Settings(_env_file=None, environment="testing")
    assert defaults.auth_enabled is False
    with pytest.raises(ValidationError, match="different"):
        Settings(
            _env_file=None,
            environment="testing",
            auth_enabled=True,
            auth_jwt_secret="a" * 32,
            auth_otp_secret="a" * 32,
            auth_delivery_encryption_key=TEST_DELIVERY_KEY,
        )


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_mock_auth_providers_are_rejected_in_deployment_environments(
    environment: str,
) -> None:
    with pytest.raises(ValidationError, match="not allowed"):
        Settings(
            _env_file=None,
            environment=environment,
            auth_email_provider="mock",
        )


def test_development_can_use_mock_providers() -> None:
    settings = Settings(
        _env_file=None,
        environment="development",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
        auth_email_provider="mock",
        auth_sms_provider="mock",
    )
    assert settings.auth_email_provider == "mock"


def test_production_auth_requires_delivery_providers() -> None:
    with pytest.raises(ValidationError, match="configured email and SMS"):
        Settings(
            _env_file=None,
            environment="production",
            auth_enabled=True,
            auth_jwt_secret="j" * 32,
            auth_otp_secret="o" * 32,
            auth_delivery_encryption_key=TEST_DELIVERY_KEY,
            auth_email_provider="smtp",
            auth_smtp_host="smtp.example.org",
            auth_email_from="no-reply@example.org",
            auth_smtp_username="mailer",
            auth_smtp_password="smtp-secret-placeholder",
        )


def test_production_auth_requires_database_and_explicit_origins() -> None:
    with pytest.raises(ValidationError, match="requires MongoDB"):
        Settings(
            _env_file=None,
            environment="production",
            auth_enabled=True,
            auth_jwt_secret="j" * 32,
            auth_otp_secret="o" * 32,
            auth_delivery_encryption_key=TEST_DELIVERY_KEY,
            auth_email_provider="smtp",
            auth_smtp_host="smtp.example.org",
            auth_smtp_username="mailer",
            auth_smtp_password="smtp-secret-placeholder",
            auth_email_from="no-reply@example.org",
            auth_sms_provider="http",
            auth_sms_url="https://sms.example.org",
            auth_sms_token="sms-secret-placeholder",
            auth_sms_sender="OPV",
            cors_origins=("https://app.example.org",),
            mongodb_enabled=False,
        )


def test_auth_requires_a_valid_outbox_encryption_key() -> None:
    with pytest.raises(ValidationError, match="AUTH_DELIVERY_ENCRYPTION_KEY"):
        Settings(
            _env_file=None,
            environment="testing",
            auth_enabled=True,
            auth_jwt_secret="j" * 32,
            auth_otp_secret="o" * 32,
        )
    with pytest.raises(ValidationError, match="valid Fernet key"):
        Settings(
            _env_file=None,
            environment="testing",
            auth_delivery_encryption_key="not-a-key",
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://sms.example.org",
        "https://user:password@sms.example.org",
        "https://sms.example.org/#secret",
    ],
)
def test_sms_provider_url_rejects_insecure_or_credentialed_urls(url: str) -> None:
    with pytest.raises(ValidationError, match="AUTH_SMS_URL"):
        Settings(_env_file=None, auth_sms_url=url)


@pytest.mark.parametrize("timeout_ms", [0, 60001])
def test_mongodb_wait_queue_timeout_is_bounded(timeout_ms: int) -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            mongodb_enabled=False,
            mongodb_wait_queue_timeout_ms=timeout_ms,
        )
