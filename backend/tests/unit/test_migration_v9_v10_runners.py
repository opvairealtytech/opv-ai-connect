from __future__ import annotations

from typing import Any, Never

import pytest

from app.core.v8_target import (
    ATLAS_HOST,
    DEVELOPMENT,
    V9_MIGRATION_USER,
    V10_MIGRATION_USER,
)
from scripts import migrate_v9, migrate_v10


def offline(*args: Any, **kwargs: Any) -> Never:
    del args, kwargs
    pytest.fail("Unexpected connection or settings access")


@pytest.mark.parametrize("runner", [migrate_v9, migrate_v10])
def test_offline_plans(runner: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "AsyncMongoClient", offline)
    runner.main(["--dry-run"])


@pytest.mark.parametrize("runner", [migrate_v9, migrate_v10])
def test_confirmation_before_connection(
    runner: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "AsyncMongoClient", offline)
    with pytest.raises(SystemExit):
        runner.main(["--apply", "--confirm-target", DEVELOPMENT])


def test_v9_atlas_target_uri_is_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    uri = f"mongodb+srv://{V9_MIGRATION_USER}:synthetic%21@{ATLAS_HOST}/{DEVELOPMENT}"
    monkeypatch.setenv("MIGRATION_V9_MONGODB_URI", uri)
    monkeypatch.delenv("MONGODB_URI", raising=False)
    assert migrate_v9.atlas_uri() == uri


@pytest.mark.parametrize(
    ("runner", "env", "user"),
    [
        (migrate_v9, "MIGRATION_V9_MONGODB_URI", V9_MIGRATION_USER),
        (migrate_v10, "MIGRATION_V10_MONGODB_URI", V10_MIGRATION_USER),
    ],
)
def test_wrong_identity_rejected(
    runner: Any,
    env: str,
    user: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del user
    uri = f"mongodb+srv://api:synthetic%21@{ATLAS_HOST}/{DEVELOPMENT}"
    monkeypatch.setenv(env, uri)
    monkeypatch.delenv("MONGODB_URI", raising=False)
    with pytest.raises(SystemExit):
        runner.atlas_uri()
