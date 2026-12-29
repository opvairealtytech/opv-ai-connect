import argparse
import asyncio
from datetime import timedelta

from pymongo.errors import PyMongoError

from app.core.config import RegistrationCleanupSettings
from app.db.base import utc_now
from app.db.mongo import MongoDatabase

CLEANUP_DATABASE = "opv_ai_connect_dev"


def abandoned_registration_query(cutoff: object) -> dict[str, object]:
    return {
        "status": "pending",
        "deleted_at": None,
        "email_verified_at": None,
        "phone_verified_at": None,
        "onboarding_status": {
            "$in": [
                "pending_email_verification",
                "pending_phone_verification",
            ]
        },
        "created_at": {"$lt": cutoff},
    }


def fail(message: str) -> None:
    raise SystemExit(message)


async def run_cleanup(*, apply: bool, retention_days: int) -> None:
    settings = RegistrationCleanupSettings()
    if (
        settings.environment != "development"
        or settings.mongodb_database != CLEANUP_DATABASE
        or not settings.mongodb_enabled
        or settings.mongodb_uri is None
    ):
        fail(
            "Cleanup requires REGISTRATION_CLEANUP_MONGODB_URI and enabled "
            "development MongoDB using opv_ai_connect_dev."
        )
    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            fail("Cleanup database connection failed.")
        cutoff = utc_now() - timedelta(days=retention_days)
        query = abandoned_registration_query(cutoff)
        if not apply:
            count = await mongo.database["users"].count_documents(query)
            print(f"Dry run: {count} protected-safe abandoned registrations match.")
            return
        result = await mongo.database["users"].delete_many(query)
        print(f"Deleted {result.deleted_count} abandoned registrations.")
    except PyMongoError as exc:
        fail(f"Cleanup failed ({type(exc).__name__}).")
    finally:
        await mongo.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Safely dry-run or clean abandoned pending registrations."
    )
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-target", help="Must equal opv_ai_connect_dev.")
    parser.add_argument("--retention-days", type=int, default=30)
    args = parser.parse_args()
    if args.retention_days < 1 or args.retention_days > 365:
        fail("--retention-days must be between 1 and 365.")
    if args.apply and args.confirm_target != CLEANUP_DATABASE:
        fail("Apply requires --confirm-target opv_ai_connect_dev.")
    asyncio.run(run_cleanup(apply=args.apply, retention_days=args.retention_days))


if __name__ == "__main__":
    main()
