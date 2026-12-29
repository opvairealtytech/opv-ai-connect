from __future__ import annotations

import argparse
import asyncio
import secrets

from pymongo import AsyncMongoClient

from app.db.initialization import initialize_database
from app.db.migration_v7 import migrate_v7
from app.db.migration_v8 import migrate_v8

URI = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"
DATABASE = "opv_ai_connect_v8_rehearse"


async def rehearse(uri: str) -> None:
    if uri != URI:
        raise SystemExit("V8 rehearsal must use loopback.")
    client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(uri, tz_aware=True)
    name = f"{DATABASE}_{secrets.token_hex(12)}"
    if name in await client.list_database_names():
        await client.close()
        raise SystemExit("Rehearsal database already exists.")
    database = client.get_database(name)
    try:
        await initialize_database(database, apply=True)
        await migrate_v7(database)
        await migrate_v8(database)
        await migrate_v8(database)
        invitations = await database["organization_invitations"].index_information()
        outbox = await database["organization_invitation_outbox"].index_information()
        if (
            "organization_invitations_token_uq" not in invitations
            or "organization_invitation_outbox_delivery_uq" not in outbox
        ):
            raise SystemExit("V8 required indexes were not created.")
    finally:
        await client.drop_database(name)
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--uri", default=URI)
    args = parser.parse_args()
    if not args.apply:
        print(
            "Dry run: disposable local V6 -> V7 -> V8 twice, verify indexes "
            "and drop scratch database. Pass --apply to execute."
        )
        return
    asyncio.run(rehearse(args.uri))
    print("V7-to-V8 rehearsal passed twice; disposable database removed.")


if __name__ == "__main__":
    main()
