import pytest
from pymongo import AsyncMongoClient

from app.db.migration_v8 import MigrationConflict
from app.db.migration_v9 import inspect_v9
from scripts import rehearse_migration_v9 as runner

NAME = "opv_v9_rehearse_" + "a" * 32


def test_offline(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("unexpected connection")

    monkeypatch.setattr(runner, "AsyncMongoClient", forbidden)
    runner.main([])
    runner.main(["--dry-run"])
    assert capsys.readouterr().out.count("Offline") == 2


@pytest.mark.parametrize(
    "args",
    [
        ["--apply"],
        ["--inspect"],
        ["--apply", "--database", NAME],
        ["--apply", "--database", NAME, "--confirm-target", NAME + "b"],
        ["--inspect", "--confirm-target", NAME, "--database", NAME],
        ["--inspect", "--apply", "--database", NAME],
        ["--inspect", "--database", "opv_ai_connect_dev"],
        ["--inspect", "--database", "opv_v9_rehearse_test"],
        ["--inspect", "--database", NAME + "\n"],
        ["--uri", "mongodb+srv://redact-me.invalid/"],
        ["--uri", "mongodb://127.0.0.1,redact-me.invalid/"],
        ["--uri", "mongodb://127.0.0.1:27017/?directConnection=false"],
        ["--uri", "mongodb://redact-me@127.0.0.1:27017/"],
        ["--unexpected", "redact-me"],
    ],
)
def test_reject_before_connection(
    args: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("unexpected connection")

    monkeypatch.setattr(runner, "AsyncMongoClient", forbidden)
    with pytest.raises(SystemExit) as error:
        runner.main(args)
    output = capsys.readouterr()
    assert "redact-me" not in str(error.value) + output.err + output.out


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "host,replica,direct",
    [
        ("example.invalid", "rs0", True),
        ("127.0.0.1", "other", True),
        ("127.0.0.1", "rs0", False),
    ],
)
async def test_direct_entry_rejects_unsafe_client(
    host: str, replica: str, direct: bool
) -> None:
    client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
        host, connect=False, replicaSet=replica, directConnection=direct
    )
    try:
        with pytest.raises(MigrationConflict, match="loopback"):
            await inspect_v9(client[NAME])
    finally:
        await client.close()
