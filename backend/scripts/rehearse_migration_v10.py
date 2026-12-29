"""Inspect or upgrade a disposable loopback V9 fixture to additive V10."""

import argparse
import asyncio
from typing import Never

from pymongo import AsyncMongoClient

from app.core.v8_target import LOCAL_URI
from app.db.migration_v8 import MigrationConflict
from app.db.migration_v10 import inspect_v10, migrate_v10, validate_name


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise SystemExit("Invalid V10 arguments. Use --help.")


async def run(name: str, confirmation: str | None) -> None:
    validate_name(name)
    client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
        LOCAL_URI, tz_aware=True, serverSelectionTimeoutMS=5000, w="majority"
    )
    try:
        database = client.get_database(name)
        if confirmation is not None:
            await migrate_v10(database, confirm_target=confirmation)
            print("Verified V10. Fixture retained.")
        else:
            plan = await inspect_v10(database)
            print(f"Verified V{plan.version}. Read-only inspection.")
            for collection in plan.create:
                print("Missing collection", collection)
            for index in plan.missing_indexes:
                print("Missing index", index)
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
            print("Offline V9 to additive V10 plan. No connection.")
            print("knowledge_sources, knowledge_revisions, knowledge_chunks")
            return
        if not args.database:
            raise SystemExit("Explicit disposable --database required.")
        asyncio.run(run(args.database, args.confirm_target))
    except MigrationConflict as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        raise SystemExit(
            f"V10 stopped ({type(exc).__name__}). Inspect before retrying."
        ) from None


if __name__ == "__main__":
    main()
