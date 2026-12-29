"""Explicit V7 to V8 migration. No connection unless inspecting or applying."""

import argparse
import asyncio

from pymongo import AsyncMongoClient

from app.core.config import MigrationSettings
from app.core.v8_target import (
    DEVELOPMENT,
    LOCAL_URI,
    approved_atlas_uri,
    validate_restore,
)
from app.db.migration_v8 import INDEXES, MigrationConflict, inspect_v8, migrate_v8


async def _run(restore: str | None, apply: bool, uri: str) -> None:
    client: AsyncMongoClient[dict[str, object]]
    if restore is not None:
        validate_restore(restore)
        client = AsyncMongoClient(
            LOCAL_URI, tz_aware=True, serverSelectionTimeoutMS=5000
        )
    else:
        client = AsyncMongoClient(
            uri,
            tls=True,
            authSource="admin",
            retryWrites=True,
            w="majority",
            tz_aware=True,
            serverSelectionTimeoutMS=10000,
        )
    try:
        db = client.get_database(restore or DEVELOPMENT)
        plan = await inspect_v8(db)
        print(f"Verified source V{plan.version}.")
        for name in plan.create:
            print(f"Missing collection {name}")
        for index in plan.missing:
            print(f"Missing index {index}")
        if not apply:
            print("Read-only inspection complete.")
            return
        if plan.version == 7:
            await migrate_v8(db)
            print("V8 applied and verified.")
        else:
            print("V8 verified. No writes required.")
    finally:
        await client.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true", help="Print offline plan (default)"
    )
    mode.add_argument("--inspect", action="store_true", help="Read-only preflight")
    mode.add_argument("--apply", action="store_true", help="Apply after preflight")
    parser.add_argument("--restore", help="Unique restored database on local rs0 only")
    parser.add_argument("--confirm-target")
    parser.add_argument(
        "--backup-and-restore-verified",
        action="store_true",
        help="Attest fresh V7 backup and successful isolated restore rehearsal",
    )
    args = parser.parse_args(argv)
    if args.restore is not None:
        validate_restore(args.restore)
    if args.apply:
        if args.confirm_target != (args.restore or DEVELOPMENT):
            parser.error(
                "--apply requires --confirm-target matching the exact database"
            )
        if args.restore is None and not args.backup_and_restore_verified:
            parser.error("Confirm fresh backup and tested restore before Atlas apply")
    elif args.confirm_target is not None or args.backup_and_restore_verified:
        parser.error("Confirmation is only valid with --apply")
    if not args.inspect and not args.apply:
        print("Offline V7 -> V8 plan. No connection.")
        print(
            "Target: local restore"
            if args.restore
            else "Target: approved development Atlas"
        )
        for name, models in INDEXES.items():
            print(f"{name} (strict/error)")
            for model in models:
                print(" ", model.document["name"])
        print(
            "Verify all definitions before conditional version update. Verify V8 again."
        )
        return
    try:
        uri = (
            LOCAL_URI
            if args.restore is not None
            else approved_atlas_uri(MigrationSettings())
        )
        asyncio.run(_run(args.restore, args.apply, uri))
    except MigrationConflict as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        raise SystemExit(
            f"V8 operation stopped ({type(exc).__name__}). Inspect before retrying."
        ) from None


if __name__ == "__main__":
    main()
