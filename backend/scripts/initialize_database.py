import argparse
import asyncio

from pymongo.errors import PyMongoError

from app.core.config import MigrationSettings, Settings
from app.db.exceptions import MigrationOperationError
from app.db.initialization import SCHEMA_VERSION, initialize_database, schema_plan
from app.db.mongo import MongoDatabase
from app.db.repository import Database

DEVELOPMENT_DATABASE = "opv_ai_connect_dev"


def print_migration_diagnostic(exc: MigrationOperationError) -> None:
    print("Schema initialization failed.")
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


async def apply_development_schema() -> None:
    settings = MigrationSettings()
    if (
        settings.environment != "development"
        or settings.mongodb_database != DEVELOPMENT_DATABASE
        or not settings.mongodb_enabled
        or settings.mongodb_uri is None
    ):
        raise SystemExit(
            "Apply requires MONGODB_MIGRATION_URI and enabled development "
            "MongoDB using opv_ai_connect_dev."
        )

    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            raise SystemExit("Development database connection failed.")
        try:
            await initialize_database(mongo.database, apply=True)
        except MigrationOperationError as exc:
            print_migration_diagnostic(exc)
            raise SystemExit(1) from None
        except PyMongoError as exc:
            raise SystemExit(
                f"Schema initialization failed ({type(exc).__name__}); "
                "review the existing schema and data."
            ) from None
    finally:
        try:
            await mongo.close()
        except PyMongoError:
            raise SystemExit("Could not close the database client.") from None


async def inspect_development_database() -> None:
    settings = Settings()
    if (
        settings.environment != "development"
        or settings.mongodb_database != DEVELOPMENT_DATABASE
        or not settings.mongodb_enabled
        or settings.mongodb_uri is None
    ):
        raise SystemExit(
            "Inspect requires enabled MongoDB in development using opv_ai_connect_dev."
        )

    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            raise SystemExit("Development database connection failed.")

        database: Database = mongo.database
        try:
            collection_names = sorted(await database.list_collection_names())
            print("Collections:")
            if not collection_names:
                print("  (none)")
            for collection_name in collection_names:
                print(f"  {collection_name}")
                try:
                    index_information = await database[
                        collection_name
                    ].index_information()
                except PyMongoError as exc:
                    error_code = getattr(exc, "code", None)
                    code_name = getattr(exc, "code_name", None)
                    if not isinstance(code_name, str):
                        details = getattr(exc, "details", None)
                        if isinstance(details, dict):
                            candidate = details.get("codeName")
                            if isinstance(candidate, str):
                                code_name = candidate
                    raise MigrationOperationError(
                        operation="inspect collection indexes",
                        collection=collection_name,
                        index_name=None,
                        error_code=error_code if isinstance(error_code, int) else None,
                        error_code_name=code_name
                        if isinstance(code_name, str)
                        else None,
                        message=getattr(exc, "_message", None) or str(exc),
                    ) from None
                index_names = sorted(str(name) for name in index_information)
                print("  Indexes:")
                if not index_names:
                    print("    (none)")
                for index_name in index_names:
                    print(f"    {index_name}")

            try:
                version_document = await database["opv_schema_versions"].find_one(
                    {"_id": "opv-ai-connect"},
                    {"version": 1},
                )
            except PyMongoError as exc:
                error_code = getattr(exc, "code", None)
                code_name = getattr(exc, "code_name", None)
                if not isinstance(code_name, str):
                    details = getattr(exc, "details", None)
                    if isinstance(details, dict):
                        candidate = details.get("codeName")
                        if isinstance(candidate, str):
                            code_name = candidate
                raise MigrationOperationError(
                    operation="read schema version",
                    collection="opv_schema_versions",
                    index_name=None,
                    error_code=error_code if isinstance(error_code, int) else None,
                    error_code_name=code_name if isinstance(code_name, str) else None,
                    message=getattr(exc, "_message", None) or str(exc),
                ) from None
            if version_document is None:
                print("Schema version: not recorded")
            else:
                print(f"Schema version: {version_document.get('version', 'unknown')}")
        except MigrationOperationError as exc:
            print_migration_diagnostic(exc)
            raise SystemExit(1) from None
    finally:
        try:
            await mongo.close()
        except PyMongoError:
            raise SystemExit("Could not close the database client.") from None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Plan or explicitly apply the development database schema."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=f"Apply schema version {SCHEMA_VERSION} to the development database.",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Read collection names, index names and schema version only.",
    )
    args = parser.parse_args()
    if args.apply and args.inspect:
        raise SystemExit("Use --inspect or --apply, not both.")
    if args.inspect:
        asyncio.run(inspect_development_database())
        return
    if args.apply:
        asyncio.run(apply_development_schema())
        print("Development database schema initialized.")
        return
    for operation in schema_plan():
        print(operation)
    print("Plan only. Pass --apply to connect and modify the development database.")


if __name__ == "__main__":
    main()
