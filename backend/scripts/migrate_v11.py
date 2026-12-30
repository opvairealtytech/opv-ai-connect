"""Explicit V10 to V11 migration. No connection unless inspecting or applying."""

from __future__ import annotations

import argparse
import asyncio
import os
import re

from pymongo import AsyncMongoClient

from app.core.v8_target import (
    DEVELOPMENT,
    LOCAL_URI,
    V11_MIGRATION_USER,
    approved_atlas_uri_for_user,
)
from app.db.migration_v8 import MigrationConflict
from app.db.migration_v11 import (
    V11_OUTBOX_COLLECTIONS,
    V11_WEBHOOK_COLLECTION,
    inspect_v11,
    migrate_v11,
    webhook_indexes,
)


def validate_restore(name: str) -> None:
    if not re.fullmatch(r"opv_v11_restore_[0-9a-f]{32}", name):
        raise SystemExit("Use opv_v11_restore_<32 lowercase hex digits>.")


def atlas_uri() -> str:
    uri = os.getenv("MIGRATION_V11_MONGODB_URI")
    if not uri:
        raise SystemExit("MIGRATION_V11_MONGODB_URI is required.")
    if os.getenv("MONGODB_URI"):
        raise SystemExit("Runtime MONGODB_URI is not permitted for migration.")
    return approved_atlas_uri_for_user(uri, V11_MIGRATION_USER)


async def run(restore: str | None, apply: bool, uri: str) -> None:
    client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
        uri,
        tz_aware=True,
        serverSelectionTimeoutMS=5000 if restore else 10000,
        w="majority",
    )
    try:
        db = client.get_database(restore or DEVELOPMENT)
        plan = await inspect_v11(db, atlas=restore is None)
        print(f"Verified source V{plan.version}.")
        for name in plan.create_collections:
            print(f"Missing collection {name}")
        for index in plan.missing_indexes:
            print(f"Missing index {index}")
        for col in plan.update_validators:
            print(f"Outdated validator {col}")
        if not apply:
            print("Read-only inspection complete.")
            return
        if plan.version == 10:
            await migrate_v11(db, confirm_target=db.name, atlas=restore is None)
            print("V11 applied and verified.")
        else:
            print("V11 verified. No writes required.")
    finally:
        await client.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--inspect", action="store_true")
    modes.add_argument("--apply", action="store_true")
    parser.add_argument("--restore")
    parser.add_argument("--confirm-target")
    parser.add_argument("--backup-and-restore-verified", action="store_true")
    parser.add_argument("--backup-sha256")
    args = parser.parse_args(argv)
    if args.restore:
        validate_restore(args.restore)
    if args.apply:
        if args.confirm_target != (args.restore or DEVELOPMENT):
            parser.error("--apply requires exact --confirm-target.")
        if args.restore is None:
            if not args.backup_and_restore_verified:
                parser.error("Confirm fresh backup and tested restore.")
            if not args.backup_sha256 or not re.fullmatch(
                r"[0-9A-Fa-f]{64}", args.backup_sha256
            ):
                parser.error("Supply --backup-sha256 for Atlas apply.")
    elif args.confirm_target or args.backup_and_restore_verified or args.backup_sha256:
        parser.error("Apply confirmations require --apply.")
    if not args.inspect and not args.apply:
        print("Offline V10 -> V11 plan. No connection.")
        print(f"Create collection: {V11_WEBHOOK_COLLECTION}")
        for model in webhook_indexes():
            print(f"Create index: {model.document['name']}")
        for col in V11_OUTBOX_COLLECTIONS:
            print(f"Update validator (collMod): {col}")
        return
    try:
        uri = LOCAL_URI if args.restore else atlas_uri()
        asyncio.run(run(args.restore, args.apply, uri))
    except MigrationConflict as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        raise SystemExit(f"V11 operation stopped ({type(exc).__name__}).") from None


if __name__ == "__main__":
    main()
