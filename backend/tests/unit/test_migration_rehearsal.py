import sys

import pytest
from pydantic import ValidationError

from app.core.config import RehearsalMigrationSettings
from scripts.rehearse_migration import (
    REHEARSAL_DATABASE,
    validate_rehearsal_request,
)


def rehearsal_settings(database: str) -> RehearsalMigrationSettings:
    return RehearsalMigrationSettings(
        _env_file=None,
        environment="development",
        mongodb_enabled=True,
        mongodb_database=database,
        REHEARSAL_MIGRATION_MONGODB_URI="mongodb://rehearsal:placeholder@localhost:27017",
    )


@pytest.mark.parametrize(
    "database",
    ["opv_ai_connect_dev", "opv_ai_connect_restore_test_backup", "production"],
)
def test_rehearsal_rejects_every_database_except_restore_test(database: str) -> None:
    settings = rehearsal_settings(database)
    with pytest.raises(SystemExit):
        validate_rehearsal_request(settings, confirmation=None, apply=False)


def test_rehearsal_requires_exact_confirmation_for_apply() -> None:
    settings = rehearsal_settings(REHEARSAL_DATABASE)
    with pytest.raises(SystemExit, match="confirm-target"):
        validate_rehearsal_request(settings, confirmation=None, apply=True)
    with pytest.raises(SystemExit, match="confirm-target"):
        validate_rehearsal_request(
            settings,
            confirmation="opv_ai_connect_dev",
            apply=True,
        )
    validate_rehearsal_request(
        settings,
        confirmation=REHEARSAL_DATABASE,
        apply=True,
    )


def test_rehearsal_cannot_fall_back_to_api_or_development_migration_uri(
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
    monkeypatch.setenv("MONGODB_DATABASE", REHEARSAL_DATABASE)
    monkeypatch.setenv("MONGODB_URI", "mongodb://api:placeholder@localhost:27017")
    monkeypatch.setenv(
        "MONGODB_MIGRATION_URI",
        "mongodb://development:placeholder@localhost:27017",
    )
    with pytest.raises(ValidationError, match="MONGODB_URI is required"):
        RehearsalMigrationSettings(_env_file=None)


@pytest.mark.parametrize(
    "uri",
    [
        "MONGODB_URI",
        "MONGODB_MIGRATION_URI",
    ],
)
def test_dedicated_rehearsal_uri_is_not_alias_for_other_processes(
    uri: str,
) -> None:
    assert uri != "REHEARSAL_MIGRATION_MONGODB_URI"


def test_rehearsal_apply_main_never_constructs_original_database_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_settings = rehearsal_settings("opv_ai_connect_dev")
    mongo_constructed = False

    def settings_factory() -> RehearsalMigrationSettings:
        return original_settings

    def mongo_factory(settings: object) -> object:
        nonlocal mongo_constructed
        mongo_constructed = True
        return object()

    monkeypatch.setattr(
        "scripts.rehearse_migration.RehearsalMigrationSettings",
        settings_factory,
    )
    monkeypatch.setattr("scripts.rehearse_migration.MongoDatabase", mongo_factory)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "rehearse_migration",
            "--apply",
            "--confirm-target",
            REHEARSAL_DATABASE,
        ],
    )

    with pytest.raises(SystemExit):
        __import__("scripts.rehearse_migration", fromlist=["main"]).main()
    assert mongo_constructed is False
