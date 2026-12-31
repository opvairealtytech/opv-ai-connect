import os
import sys
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

from app.core.config import RESEND_ADDRESS, AuthWorkerSettings
from app.core.v8_target import ATLAS_HOST, DEVELOPMENT
from scripts import dev_runtime as dev
from scripts.dev_replica import DATABASES, uri


def fixture(role: str, mock: bool) -> dict[str, str]:
    name = DATABASES[int(mock)]
    return {
        dev.URIS[role]: uri(f"{name}_{role}", "fixture"),
        "MONGODB_DATABASE": name,
        "ENVIRONMENT": "development",
        "AUTH_JWT_SECRET": "a" * 48,
        "AUTH_OTP_SECRET": "b" * 48,
        "AUTH_DELIVERY_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "MONGODB_ENABLED": "true",
        "AUTH_ENABLED": "true",
        "AUTH_SMS_PROVIDER": "mock" if mock else "disabled",
        "AUTH_EMAIL_PROVIDER": "mock" if mock else "disabled",
        "AUTH_EMAIL_FROM": RESEND_ADDRESS,
        "AUTH_SMS_ALLOWED_COUNTRIES": '["IN"]',
        "PORT": "8001" if mock else "8000",
        "CORS_ORIGINS": dev.ORIGINS,
    }


@pytest.mark.parametrize("role", list(dev.ROLES))
def test_mock_isolated(role: str) -> None:
    values = fixture(role, True)
    with patch.dict(os.environ, {"RESEND_API_KEY": "unused", "AUTH_ENABLED": "false"}):
        config = dev.validate(role, values, True)
        assert config.auth_enabled and config.auth_email_provider == "mock"
        assert "RESEND_API_KEY" not in os.environ
        for changes in (
            {"MONGODB_DATABASE": DATABASES[0]},
            {dev.URIS[role]: "mongodb+srv://user:fixture@example.invalid/"},
            {"AUTH_EMAIL_PROVIDER": "resend"},
            {"TWOFACTOR_API_KEY": "unused"},
            {"RESEND_API_KEY": "unused"},
        ):
            with pytest.raises(RuntimeError):
                dev.validate(role, values | changes, True)


@pytest.mark.parametrize("mode", ["sms", "email"])
def test_live_worker_has_one_scoped_provider(mode: str) -> None:
    inputs = (
        ["+919876543210"] * 2 + ["synthetic_fixture_1234"]
        if mode == "sms"
        else ["person@example.org"] * 2 + ["re_" + "x" * 20]
    )
    with (
        patch.dict(os.environ, {}, clear=False),
        patch.object(sys, "argv", ["test"]),
        patch.object(dev, "read", return_value=fixture("otp", False)),
        patch.object(dev, "hidden", side_effect=inputs),
        patch(
            "builtins.input",
            return_value="APPROVED" if mode == "sms" else "SEND ONE EMAIL",
        ),
        patch("scripts.auth_delivery_worker.main") as send,
    ):

        def inspect() -> None:
            config = AuthWorkerSettings(_env_file=None)
            if mode == "sms":
                assert sys.argv[1:] == ["--twofactor-once"]
                assert config.auth_sms_provider == "2factor_custom_live"
                assert config.auth_email_provider == "disabled"
                assert config.twofactor_template_name == "OPV_PRORTAL"
                assert len(config.twofactor_allowed_numbers) == 1
            else:
                assert sys.argv[1:] == ["--resend-once"]
                assert config.auth_email_provider == "resend"
                assert config.auth_sms_provider == "disabled"
                assert len(config.resend_allowed_recipients) == 1

        send.side_effect = inspect
        dev.live("otp", mode)
        send.assert_called_once()
        assert not {"TWOFACTOR_API_KEY", "RESEND_API_KEY"}.intersection(os.environ)


def test_hidden_atlas_credentials_are_scoped_and_encoded() -> None:
    with patch.object(
        dev,
        "hidden",
        side_effect=[part for role in dev.ROLES for part in (role, "example@/?#%")],
    ):
        urls = dev.atlas_uris()
    assert len(set(urls.values())) == 4
    assert all("%40%2F%3F%23%25" in url for url in urls.values())
    with patch.object(dev, "hidden", side_effect=["same", "fixture", "same"]):
        with pytest.raises(RuntimeError):
            dev.atlas_uris()


@pytest.mark.asyncio
async def test_disabled_worker_never_claims_jobs() -> None:
    from scripts.auth_delivery_worker import run_worker

    with patch.dict(os.environ, {}):
        config = dev.validate("otp", fixture("otp", False), False)
        assert isinstance(config, AuthWorkerSettings)
        with pytest.raises(SystemExit, match="No delivery provider"):
            await run_worker(config)


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["", "missing", "duplicate", "mismatch", "cluster"])
async def test_atlas_preflight(
    problem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    profiles = {role: fixture(role, False) for role in dev.ROLES}
    for role, values in profiles.items():
        values["MONGODB_DATABASE"] = DEVELOPMENT
        values["AUTH_DELIVERY_ENCRYPTION_KEY"] = profiles["api"][
            "AUTH_DELIVERY_ENCRYPTION_KEY"
        ]
        values[dev.URIS[role]] = (
            f"mongodb+srv://{role}:private-fixture@{ATLAS_HOST}/"
            "?retryWrites=true&w=majority&tls=true"
        )
    profiles["api"].update(
        AUTH_EMAIL_PROVIDER="resend", AUTH_SMS_PROVIDER="2factor_custom_live"
    )
    worker = profiles["notification"]
    field = dev.URIS["notification"]
    if problem == "missing":
        del worker["AUTH_ENABLED"]
        field = "AUTH_ENABLED"
    elif problem == "duplicate":
        worker[field] = profiles["api"][dev.URIS["api"]]
    elif problem == "mismatch":
        field = "AUTH_OTP_SECRET"
        worker[field] = "private-fixture" * 4
    elif problem == "cluster":
        worker[field] = worker[field].replace(ATLAS_HOST, "other.invalid")
    with (
        patch.dict(os.environ, {}),
        patch.object(dev, "read", side_effect=list(profiles.values())),
        patch.object(dev, "MongoDatabase") as database,
    ):
        if problem:
            with pytest.raises(dev.ProfileError) as error:
                await dev.check(False, atlas=True)
            assert "notification" in str(error.value) and field in str(error.value)
            assert "private-fixture" not in str(error.value)
        else:
            await dev.check(False)
            assert "Offline only" in capsys.readouterr().out
        database.assert_not_called()
