"""Inspect or upgrade a disposable loopback V10 fixture to additive V11."""

import argparse
import asyncio
from typing import Never

from pymongo import AsyncMongoClient

from app.core.v8_target import LOCAL_URI
from app.db.migration_v8 import MigrationConflict
from app.db.migration_v11 import (
    V11_OUTBOX_COLLECTIONS,
    V11_WEBHOOK_COLLECTION,
    inspect_v11,
    migrate_v11,
    validate_name,
)


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise SystemExit("Invalid V11 arguments. Use --help.")


async def run(name: str, confirmation: str | None) -> None:
    validate_name(name)
    client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
        LOCAL_URI, tz_aware=True, serverSelectionTimeoutMS=5000, w="majority"
    )
    try:
        database = client.get_database(name)
        if confirmation is not None:
            await migrate_v11(database, confirm_target=confirmation)
            print("Verified V11. Fixture retained.")
        else:
            plan = await inspect_v11(database)
            print(f"Verified V{plan.version}. Read-only inspection.")
            for collection in plan.create_collections:
                print("Missing collection", collection)
            for index in plan.missing_indexes:
                print("Missing index", index)
            for col in plan.update_validators:
                print("Outdated validator", col)
    finally:
        await client.close()


def main(argv: list[str] | None = None) -> None:
    parser = Parser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("--dry-run", "--inspect", "--apply"):
        modes.add_argument(mode, action="store_true")
    parser.add_argument("--database")
    parser.add_argument("--confirm-target")
    parser.add_argument("--uri", default=LOCAL_URI, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.uri != LOCAL_URI:
        raise SystemExit("Only the pinned direct loopback replica set is allowed.")
    if args.apply and (not args.database or args.confirm_target != args.database):
        raise SystemExit("--apply requires --confirm-target matching --database.")
    if not args.apply and args.confirm_target is not None:
        raise SystemExit("Confirmation is valid only with --apply.")
    try:
        if args.database is not None:
            validate_name(args.database)
        if not args.apply and not args.inspect:
            print("Offline V10 to additive V11 plan. No connection.")
            print(f"Create: {V11_WEBHOOK_COLLECTION}")
            print("Update validators:", ", ".join(V11_OUTBOX_COLLECTIONS))
            return
        if not args.database:
            raise SystemExit("Explicit disposable --database required.")
        asyncio.run(run(args.database, args.confirm_target))
    except MigrationConflict as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        raise SystemExit(
            f"V11 stopped ({type(exc).__name__}). Inspect before retrying."
        ) from None


if __name__ == "__main__":
    main()
