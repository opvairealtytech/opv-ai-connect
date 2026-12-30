from __future__ import annotations

import ipaddress
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from scripts import communication_pilot as pilot


def test_pilot_roles_are_database_scoped_and_non_destructive() -> None:
    roles = pilot.role_definitions()

    for role in roles.values():
        for privilege in cast(list[dict[str, object]], role["privileges"]):
            resource = cast(dict[str, object], privilege["resource"])
            actions = cast(list[str], privilege["actions"])
            assert resource["db"] == pilot.DATABASE_NAME
            assert not set(actions) & pilot._FORBIDDEN_ACTIONS

    for name in (
        "opv_communication_pilot_api",
        "opv_communication_pilot_worker",
    ):
        privileges = cast(list[dict[str, object]], roles[name]["privileges"])
        assert all(
            cast(dict[str, object], privilege["resource"])["collection"]
            for privilege in privileges
        )

    migration_privileges = cast(
        list[dict[str, object]],
        roles["opv_communication_pilot_migration"]["privileges"],
    )
    assert any(
        cast(dict[str, object], privilege["resource"])["collection"] == ""
        and {"createCollection", "listCollections"}
        <= set(cast(list[str], privilege["actions"]))
        for privilege in migration_privileges
    )


def test_pilot_bootstrap_elects_replica_before_creating_first_user() -> None:
    credentials = {
        "bootstrap_password": "test-only",
        "api_password": "test-only",
        "worker_password": "test-only",
        "migration_password": "test-only",
    }

    script = pilot._role_script(credentials)

    assert script.index("rs.initiate({") < script.index("admin.createUser({")
    assert script.index("admin.dropUser(") > script.rindex("admin.createUser(")


def test_api_runtime_environment_excludes_worker_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "RESEND_API_KEY",
        "RESEND_ALLOWED_RECIPIENTS",
        "TWOFACTOR_API_KEY",
        "TWOFACTOR_ALLOWED_NUMBERS",
    ):
        monkeypatch.setenv(name, "test-only")

    environment = pilot._runtime_environment(
        "api",
        {
            "auth_jwt_secret": "test-only",
            "auth_otp_secret": "test-only",
            "auth_delivery_encryption_key": "test-only",
            "api_password": "test-only",
            "worker_password": "test-only",
            "migration_password": "test-only",
        },
        email_provider="mock",
    )

    assert "RESEND_API_KEY" not in environment
    assert "RESEND_ALLOWED_RECIPIENTS" not in environment
    assert "AUTH_WORKER_MONGODB_URI" not in environment
    assert environment["AUTH_SMS_PROVIDER"] == "disabled"
    assert "TWOFACTOR_API_KEY" not in environment
    assert "TWOFACTOR_ALLOWED_NUMBERS" not in environment


@pytest.mark.parametrize("provider", ["2factor_live", "2factor_custom_live"])
def test_api_can_queue_sms_without_worker_secrets(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    for name in (
        "TWOFACTOR_API_KEY",
        "TWOFACTOR_ALLOWED_NUMBERS",
        "TWOFACTOR_TEMPLATE_NAME",
        "TWOFACTOR_LIVE_ENABLED",
    ):
        monkeypatch.setenv(name, "test-only")

    environment = pilot._runtime_environment(
        "api",
        {
            "auth_jwt_secret": "test-only",
            "auth_otp_secret": "test-only",
            "auth_delivery_encryption_key": "test-only",
            "api_password": "test-only",
            "worker_password": "test-only",
            "migration_password": "test-only",
        },
        email_provider="mock",
        sms_provider=provider,
    )

    assert environment["AUTH_SMS_PROVIDER"] == provider
    assert environment["AUTH_SMS_ALLOWED_COUNTRIES"] == '["IN"]'
    assert environment["AUTH_SMS_CIRCUIT_BREAKER_ENABLED"] == "true"
    assert "TWOFACTOR_API_KEY" not in environment
    assert "TWOFACTOR_ALLOWED_NUMBERS" not in environment
    assert "TWOFACTOR_TEMPLATE_NAME" not in environment
    assert "TWOFACTOR_LIVE_ENABLED" not in environment


@pytest.mark.parametrize(
    ("custom_otp", "expected_provider", "worker_exit"),
    [
        (False, "2factor_live", 0),
        (True, "2factor_custom_live", 0),
        (True, "2factor_custom_live", 1),
    ],
)
def test_twofactor_one_shot_passes_secrets_only_to_worker_and_clears_parent(
    monkeypatch: pytest.MonkeyPatch,
    custom_otp: bool,
    expected_provider: str,
    worker_exit: int,
) -> None:
    monkeypatch.setattr(
        pilot,
        "_read_credentials",
        lambda: {
            "auth_jwt_secret": "test-only",
            "auth_otp_secret": "test-only",
            "auth_delivery_encryption_key": "test-only",
            "api_password": "test-only",
            "worker_password": "test-only",
            "migration_password": "test-only",
        },
    )
    monkeypatch.setenv("TWOFACTOR_API_KEY", "fixture-only-key-0123456789")
    monkeypatch.setenv("TWOFACTOR_ALLOWED_NUMBERS", '["+919876543210"]')
    monkeypatch.setenv("TWOFACTOR_TEMPLATE_NAME", "OPV_PRORTAL")
    monkeypatch.setenv("TWOFACTOR_LIVE_ENABLED", "true")
    monkeypatch.setenv("TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED", "true")
    monkeypatch.setenv("TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED", "true")
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def run(*args: object, **kwargs: object) -> object:
        calls.append((args, kwargs))
        return type("Result", (), {"returncode": worker_exit})()

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit, match=str(worker_exit)):
        pilot.run_twofactor_once(custom_otp=custom_otp)

    assert len(calls) == 1
    command = calls[0][0][0]
    assert command == [
        sys.executable,
        "-m",
        "scripts.auth_delivery_worker",
        "--twofactor-once",
    ]
    assert "fixture-only-key-0123456789" not in str(command)
    environment = calls[0][1]["env"]
    assert isinstance(environment, dict)
    assert environment["TWOFACTOR_API_KEY"] == "fixture-only-key-0123456789"
    assert environment["TWOFACTOR_ALLOWED_NUMBERS"] == '["+919876543210"]'
    assert environment["AUTH_SMS_PROVIDER"] == expected_provider
    assert "MONGODB_URI" not in environment
    assert "TWOFACTOR_API_KEY" not in os.environ


def test_pilot_certificate_has_verified_loopback_san(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ca_cert = tmp_path / "ca.pem"
    ca_key = tmp_path / "ca.key"
    server_pem = tmp_path / "server.pem"
    monkeypatch.setattr(pilot, "CERT_DIR", tmp_path)
    monkeypatch.setattr(pilot, "CA_CERT", ca_cert)
    monkeypatch.setattr(pilot, "CA_KEY", ca_key)
    monkeypatch.setattr(pilot, "SERVER_CERT", server_pem)

    def create_directory(path: Path) -> None:
        path.mkdir(exist_ok=True)

    monkeypatch.setattr(pilot, "_secure_directory", create_directory)
    monkeypatch.setattr(pilot, "_secure_file", lambda _path: None)

    pilot._generate_certificates()

    authority = x509.load_pem_x509_certificate(ca_cert.read_bytes())
    server = x509.load_pem_x509_certificate(server_pem.read_bytes())
    identity = server.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    assert x509.IPAddress(ipaddress.ip_address("127.0.0.1")) in identity
    assert x509.DNSName("localhost") in identity
    assert server.issuer == authority.subject
    server.verify_directly_issued_by(authority)
    assert server_pem.read_bytes().count(b"-----BEGIN PRIVATE KEY-----") == 1
    assert serialization.load_pem_private_key(ca_key.read_bytes(), password=None)


def test_pilot_connection_uri_requires_ca_verified_tls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ca_cert = tmp_path / "ca.pem"
    monkeypatch.setattr(pilot, "CA_CERT", ca_cert)

    uri = pilot._uri("pilot-user", "generated-password")

    assert "127.0.0.1:27018" in uri
    assert "authSource=admin" in uri
    assert "replicaSet=rs0" in uri
    assert "directConnection=true" in uri
    assert "tls=true" in uri
    assert "tlsCAFile=" in uri
    assert "tlsInsecure" not in uri
    assert "tlsAllowInvalid" not in uri


def test_credentials_file_is_created_before_acl_is_applied(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    credentials_file = tmp_path / "credentials.json"
    monkeypatch.setattr(pilot, "PRIVATE_DIR", tmp_path)
    monkeypatch.setattr(pilot, "CREDENTIALS_FILE", credentials_file)
    monkeypatch.setattr(pilot, "_secure_directory", lambda _path: None)
    secured: list[Path] = []

    def secure_file(path: Path) -> None:
        assert path.is_file()
        secured.append(path)

    monkeypatch.setattr(pilot, "_secure_file", secure_file)

    pilot._write_credentials({"api_password": "test-only"})

    assert secured == [credentials_file]
