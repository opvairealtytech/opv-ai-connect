import argparse
import asyncio
import getpass
import sys

from app.core.config import NotificationWorkerSettings
from app.db.mongo import MongoDatabase
from app.modules.auth.audit_repository import AuthAuditRepository
from app.modules.auth.contact_change_repository import ContactChangeRepository
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.auth.sms_guard import SmsDeliveryGuard
from app.modules.notifications.providers import build_transactional_email_provider
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.worker import NotificationWorker


async def run_worker(
    settings: NotificationWorkerSettings,
    *,
    once: bool = False,
    resend_notification_id: str | None = None,
    check_only: bool = False,
) -> None:
    if not settings.auth_enabled or not settings.mongodb_enabled:
        raise SystemExit(
            "Enable authentication and MongoDB before starting notification worker."
        )
    if settings.auth_delivery_encryption_key is None:
        raise SystemExit("Notification encryption key is required.")
    if settings.notification_email_provider == "resend":
        if settings.environment in ("development", "testing") and (
            resend_notification_id is None or settings.debug
        ):
            raise SystemExit(
                "Development Resend delivery requires --resend-once and DEBUG=false."
            )
    elif resend_notification_id is not None:
        raise SystemExit("The selected notification provider is not Resend.")
    if resend_notification_id is not None and once:
        raise SystemExit("Select only one notification worker mode.")

    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            raise SystemExit("Notification worker database connection failed.")
        provider = build_transactional_email_provider(
            provider=settings.notification_email_provider,
            api_key=settings.notification_resend_api_key,
            timeout=settings.notification_resend_timeout_seconds,
            allowed_recipients=settings.notification_resend_allowed_recipients,
            support_email=settings.transactional_support_email,
        )
        worker = NotificationWorker(
            NotificationRepository(mongo.database),
            OtpDeliveryCipher(settings.auth_delivery_encryption_key),
            provider,
            ContactChangeRepository(mongo.database),
            AuthAuditRepository(mongo.database),
            SmsDeliveryGuard(mongo.database, settings),
            email_only=settings.notification_email_provider == "resend",
            support_email=settings.transactional_support_email,
        )
        if check_only:
            return
        if resend_notification_id is not None:
            if not await worker.process_resend_once(resend_notification_id):
                raise SystemExit("No eligible email notification for the selected ID.")
            return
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
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--once", action="store_true")
    modes.add_argument("--resend-once", action="store_true")
    modes.add_argument("--check", action="store_true")
    args = parser.parse_args()
    settings = NotificationWorkerSettings()
    notification_id = None
    if args.resend_once:
        if not sys.stdin.isatty():
            raise SystemExit("An interactive terminal is required.")
        if settings.notification_email_provider != "resend":
            raise SystemExit("Resend is not enabled for this worker.")
        notification_id = getpass.getpass("Selected email notification ID: ")
        confirmation = input(
            "One email attempt using the configured recipient allowlist. "
            "Type SEND ONE TRANSACTIONAL EMAIL to continue: "
        )
        if confirmation != "SEND ONE TRANSACTIONAL EMAIL":
            raise SystemExit("Transactional email attempt was not approved.")
    asyncio.run(
        run_worker(
            settings,
            once=args.once,
            resend_notification_id=notification_id,
            check_only=args.check,
        )
    )
    if args.check:
        print("Notification worker database ready.")


if __name__ == "__main__":
    main()
