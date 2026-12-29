import asyncio

from app.core.config import AuthWorkerSettings
from app.core.logging import configure_logging
from app.db.mongo import MongoDatabase
from app.integrations.otp.factory import build_email_provider, build_sms_provider
from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker


async def run_worker(settings: AuthWorkerSettings) -> None:
    if not settings.auth_enabled or not settings.mongodb_enabled:
        raise SystemExit(
            "Enable authentication and MongoDB before starting the worker."
        )
    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            raise SystemExit(
                "Authentication delivery worker database connection failed."
            )
        worker = AuthOtpDeliveryWorker(
            mongo.database,
            settings,
            email_provider=build_email_provider(settings),
            sms_provider=build_sms_provider(settings),
            logger=configure_logging(settings.log_level),
        )
        await worker.run_forever()
    finally:
        await mongo.close()


def main() -> None:
    asyncio.run(run_worker(AuthWorkerSettings()))


if __name__ == "__main__":
    main()
