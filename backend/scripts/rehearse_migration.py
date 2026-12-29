import argparse
import asyncio
from typing import NoReturn

from pymongo.errors import PyMongoError

from app.core.config import RehearsalMigrationSettings
from app.db.exceptions import MigrationOperationError
from app.db.initialization import SCHEMA_VERSION, initialize_database, schema_plan
from app.db.mongo import MongoDatabase

REHEARSAL_DATABASE = "opv_ai_connect_restore_test"


def fail(message: str) -> NoReturn:
    raise SystemExit(message)


def validate_rehearsal_request(
    settings: RehearsalMigrationSettings,
    *,
    confirmation: str | None,
    apply: bool,
) -> None:
    if (
        settings.environment != "development"
        or settings.mongodb_database != REHEARSAL_DATABASE
        or not settings.mongodb_enabled
        or settings.mongodb_uri is None
    ):
        fail(
            "Rehearsal requires REHEARSAL_MIGRATION_MONGODB_URI and enabled "
            "development MongoDB using opv_ai_connect_restore_test."
        )
    if apply and confirmation != REHEARSAL_DATABASE:
        fail("Apply requires --confirm-target opv_ai_connect_restore_test.")


def print_migration_diagnostic(exc: MigrationOperationError) -> None:
    print("Schema rehearsal failed.")
    print(f"Operation: {exc.operation}")
    print(f"Collection: {exc.collection}")
    print(f"Index: {exc.index_name or 'n/a'}")
    print(
        f"MongoDB error code: {exc.error_code if exc.error_code is not None else 'n/a'}"
    )
    print(
        "MongoDB error code name: "
        f"{exc.error_code_name if exc.error_code_name is not None else 'n/a'}"
    )
    print(f"Sanitized message: {exc.sanitized_message}")


async def inspect_rehearsal_database() -> None:
    settings = RehearsalMigrationSettings()
    validate_rehearsal_request(settings, confirmation=None, apply=False)
    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            fail("Rehearsal database read-only connection failed.")
        database = mongo.database
        try:
            names = sorted(await database.list_collection_names())
            print("Collections:")
            for name in names:
                print(f"  {name}")
                indexes = await database[name].index_information()
                print("  Indexes:")
                for index_name in sorted(str(name) for name in indexes):
                    print(f"    {index_name}")
            version = await database["opv_schema_versions"].find_one(
                {"_id": "opv-ai-connect"},
                {"version": 1},
            )
            print(
                "Schema version:"
                f" {version.get('version', 'unknown') if version else 'not recorded'}"
            )
        except PyMongoError as exc:
            code = getattr(exc, "code", None)
            code_name = getattr(exc, "code_name", None)
            fail(
                "Rehearsal inspection failed "
                f"(code={code if isinstance(code, int) else 'n/a'}, "
                f"code_name={code_name if isinstance(code_name, str) else 'n/a'})."
            )
    finally:
        await mongo.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect or rehearse the schema migration without "
        "permitting other database targets."
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Connect read-only and inspect collections, indexes and schema version.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=f"Apply schema v{SCHEMA_VERSION} to the rehearsal database.",
    )
    parser.add_argument(
        "--confirm-target",
        help="Exact database name required with --apply.",
    )
    args = parser.parse_args()
    if args.inspect and args.apply:
        fail("Use --inspect or --apply, not both.")
    if not args.inspect and not args.apply:
        for operation in schema_plan():
            print(operation)
        print(
            "Dry run only. No database connection. Pass --inspect for read-only "
            "metadata or --apply with --confirm-target "
            "opv_ai_connect_restore_test for mutation."
        )
        return
    if args.inspect:
        asyncio.run(inspect_rehearsal_database())
        return

    settings = RehearsalMigrationSettings()
    validate_rehearsal_request(
        settings,
        confirmation=args.confirm_target,
        apply=True,
    )

    async def apply() -> None:
        mongo = MongoDatabase(settings)
        try:
            if not await mongo.connect():
                fail("Rehearsal database connection failed.")
            try:
                await initialize_database(mongo.database, apply=True)
            except MigrationOperationError as exc:
                print_migration_diagnostic(exc)
                raise SystemExit(1) from None
            except PyMongoError as exc:
                raise SystemExit(
                    f"Schema rehearsal failed ({type(exc).__name__}); "
                    "review the existing schema and data."
                ) from None
        finally:
            await mongo.close()

    asyncio.run(apply())
    print("Rehearsal database schema initialized.")


if __name__ == "__main__":
    main()
