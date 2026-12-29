from collections.abc import AsyncIterator
from typing import Any, Never
from unittest.mock import AsyncMock, MagicMock

import pytest
from pymongo.errors import OperationFailure

from app.core.config import MigrationSettings
from app.core.v8_target import (
    ATLAS_HOST,
    DEVELOPMENT,
    MIGRATION_USER,
    approved_atlas_uri,
)
from app.db.migration_v8 import INVITATIONS, _metadata
from scripts import migrate_v8 as runner

RESTORE = "opv_v8_restore_" + "a" * 32
URI = f"mongodb+srv://{MIGRATION_USER}:synthetic%21@{ATLAS_HOST}/"


def offline(*args: Any, **kwargs: Any) -> Never:
    pytest.fail("Unexpected configuration or network access")


def test_offline_v8_plan(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runner, "MigrationSettings", offline)
    monkeypatch.setattr(runner, "AsyncMongoClient", offline)
    for args in ([], ["--dry-run"], ["--restore", RESTORE, "--dry-run"]):
        runner.main(args)
        plan = capsys.readouterr().out
        assert "No connection" in plan and "invitation_generation_uq" in plan


@pytest.mark.parametrize(
    "args",
    [
        ["--apply"],
        ["--apply", "--confirm-target", DEVELOPMENT],
        ["--apply", "--backup-and-restore-verified", "--confirm-target", "other"],
        ["--restore", RESTORE, "--apply", "--confirm-target", DEVELOPMENT],
        ["--restore", DEVELOPMENT, "--inspect"],
        ["--restore", "opv_v8_restore_test", "--inspect"],
        ["--apply", "--inspect"],
        ["--appl"],
        ["--inspect", "--confirm-target", DEVELOPMENT],
    ],
)
def test_confirmation_before_connection(
    monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    monkeypatch.setattr(runner, "MigrationSettings", offline)
    monkeypatch.setattr(runner, "AsyncMongoClient", offline)
    with pytest.raises(SystemExit):
        runner.main(args)


def settings(uri: str, database: str = DEVELOPMENT) -> MigrationSettings:
    return MigrationSettings(
        _env_file=None,
        environment="development",
        mongodb_enabled=True,
        mongodb_database=database,
        MONGODB_MIGRATION_URI=uri,
    )


def test_approved_target_offline() -> None:
    assert approved_atlas_uri(settings(URI)) == URI


@pytest.mark.parametrize(
    ("uri", "database"),
    [
        (URI, "other"),
        (URI + "other", DEVELOPMENT),
        (URI.replace(ATLAS_HOST, "other.mongodb.net"), DEVELOPMENT),
        (URI.replace(MIGRATION_USER, "api"), DEVELOPMENT),
        (URI.replace("mongodb+srv", "mongodb"), DEVELOPMENT),
        (URI + "?authSource=other", DEVELOPMENT),
    ],
)
def test_wrong_target_rejected_offline(
    monkeypatch: pytest.MonkeyPatch, uri: str, database: str
) -> None:
    monkeypatch.setattr(runner, "AsyncMongoClient", offline)
    monkeypatch.setattr(runner, "MigrationSettings", lambda: settings(uri, database))
    with pytest.raises(SystemExit) as failure:
        runner.main(
            [
                "--apply",
                "--confirm-target",
                DEVELOPMENT,
                "--backup-and-restore-verified",
            ]
        )
    assert "synthetic" not in str(failure.value)


def test_no_runtime_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MONGODB_MIGRATION_URI", raising=False)
    monkeypatch.setenv("MONGODB_URI", URI)
    monkeypatch.setattr(runner, "AsyncMongoClient", offline)
    monkeypatch.setattr(
        runner,
        "MigrationSettings",
        lambda: MigrationSettings(
            _env_file=None,
            environment="development",
            mongodb_enabled=True,
            mongodb_database=DEVELOPMENT,
        ),
    )
    with pytest.raises(SystemExit, match="operation stopped"):
        runner.main(["--inspect"])


@pytest.mark.asyncio
async def test_atlas_metadata_filters_exact_names_in_python() -> None:
    async def metadata() -> AsyncIterator[dict[str, str]]:
        for name in (INVITATIONS.upper(), INVITATIONS + "_old", INVITATIONS):
            yield {"name": name}

    async def atlas(**kwargs: Any) -> AsyncIterator[dict[str, str]]:
        if "filter" in kwargs:
            raise OperationFailure("Unsupported filter", 8000)
        return metadata()

    db = MagicMock()
    db.list_collections = AsyncMock(side_effect=atlas)
    assert await _metadata(db, [INVITATIONS]) == {INVITATIONS: {"name": INVITATIONS}}
    db.list_collections.assert_awaited_once_with()
