import argparse
import asyncio

from app.core.config import InvitationWorkerSettings
from app.db.mongo import MongoDatabase
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.memberships.invitation_worker import InvitationWorker
from app.modules.notifications.providers import MockNotificationProvider


async def run_worker(settings: InvitationWorkerSettings, *, once: bool = False) -> None:
    if not settings.auth_enabled or not settings.mongodb_enabled:
        raise SystemExit(
            "Enable authentication and MongoDB before starting invitation worker."
        )
    if settings.auth_delivery_encryption_key is None:
        raise SystemExit("Invitation encryption key is required.")
    if settings.environment != "testing" or settings.auth_email_provider != "mock":
        raise SystemExit(
            "The invitation worker currently permits mock delivery only in testing."
        )
    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            raise SystemExit("Invitation worker database connection failed.")
        worker = InvitationWorker(
            mongo.database,
            OtpDeliveryCipher(settings.auth_delivery_encryption_key),
            MockNotificationProvider(),
            frontend_origin=settings.cors_origins[0]
            if settings.cors_origins
            else "http://127.0.0.1:5173",
        )
        while True:
            processed = await worker.process_once()
            if once:
                return
            if not processed:
                await asyncio.sleep(settings.auth_delivery_poll_interval_seconds)
    finally:
        await mongo.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(run_worker(InvitationWorkerSettings(), once=args.once))
    except Exception:
        raise SystemExit("Invitation worker unavailable.") from None


if __name__ == "__main__":
    main()
