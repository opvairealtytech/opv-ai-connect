import asyncio

from app.core.config import AuthWorkerSettings
from app.db.mongo import MongoDatabase
from app.modules.auth.audit_repository import AuthAuditRepository
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.auth.sms_guard import SmsDeliveryGuard
from app.modules.notifications.providers import MockNotificationProvider
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.worker import NotificationWorker


async def run_worker(settings: AuthWorkerSettings) -> None:
    if not settings.auth_enabled or not settings.mongodb_enabled:
        raise SystemExit(
            "Enable authentication and MongoDB before starting notification worker."
        )
    if settings.auth_delivery_encryption_key is None:
        raise SystemExit("Notification encryption key is required.")
    if settings.environment not in ("development", "testing"):
        raise SystemExit(
            "The notification worker currently permits mock delivery only "
            "in development/testing."
        )
    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            raise SystemExit("Notification worker database connection failed.")
        worker = NotificationWorker(
            NotificationRepository(mongo.database),
            OtpDeliveryCipher(settings.auth_delivery_encryption_key),
            MockNotificationProvider(),
            ContactChangeRepository(mongo.database),
            AuthAuditRepository(mongo.database),
            SmsDeliveryGuard(mongo.database, settings),
        )
        while True:
            processed = await worker.process_once()
            if not processed:
                await asyncio.sleep(settings.auth_delivery_poll_interval_seconds)
    finally:
        await mongo.close()


def main() -> None:
    asyncio.run(run_worker(AuthWorkerSettings()))


if __name__ == "__main__":
    main()
