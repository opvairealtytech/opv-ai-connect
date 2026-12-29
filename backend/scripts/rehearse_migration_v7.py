from __future__ import annotations

import argparse
import asyncio
from urllib.parse import urlsplit

from pymongo import AsyncMongoClient

from app.db.initialization import initialize_database
from app.db.migration_v7 import migrate_v7, migration_plan_v7

DEFAULT_URI = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"
DATABASE = "opv_ai_connect_v7_rehearse"


def fail(message: str) -> None:
    raise SystemExit(message)


async def rehearse(uri: str) -> None:
    parsed = urlsplit(uri)
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        fail("V7 rehearsal URI must target loopback.")
    client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
        uri, tz_aware=True, serverSelectionTimeoutMS=5000
    )
    database = client.get_database(DATABASE)
    try:
        await initialize_database(database, apply=True)
        await migrate_v7(database)
        await migrate_v7(database)
        indexes = await database["organization_creation_requests"].index_information()
        if "organization_creation_requests_actor_key_uq" not in indexes:
            fail("V7 unique idempotency index was not created.")
    finally:
        await client.drop_database(DATABASE)
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--uri", default=DEFAULT_URI)
    args = parser.parse_args()
    if not args.apply:
        print("V6-to-V7 rehearsal plan:")
        for operation in migration_plan_v7():
            print(f"- {operation}")
        print("Dry run only. Pass --apply to the disposable loopback database.")
        return
    asyncio.run(rehearse(args.uri))
    print("V6-to-V7 rehearsal passed twice; disposable database removed.")


if __name__ == "__main__":
    main()
