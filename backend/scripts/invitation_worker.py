import argparse
import asyncio
import getpass
import sys

from app.core.config import InvitationWorkerSettings
from app.db.mongo import MongoDatabase
from app.modules.auth.delivery_crypto import OtpDeliveryCipher
from app.modules.memberships.invitation_worker import InvitationWorker
from app.modules.notifications.providers import build_transactional_email_provider


async def run_worker(
    settings: InvitationWorkerSettings,
    *,
    once: bool = False,
    resend_delivery_id: str | None = None,
    check_only: bool = False,
) -> None:
    if not settings.auth_enabled or not settings.mongodb_enabled:
        raise SystemExit(
            "Enable authentication and MongoDB before starting invitation worker."
        )
    if settings.auth_delivery_encryption_key is None:
        raise SystemExit("Invitation encryption key is required.")
    if settings.invitation_email_provider == "resend":
        if settings.environment in ("development", "testing") and (
            resend_delivery_id is None or settings.debug
        ):
            raise SystemExit(
                "Development Resend delivery requires --resend-once and DEBUG=false."
            )
    elif resend_delivery_id is not None:
        raise SystemExit("The selected invitation provider is not Resend.")
    if resend_delivery_id is not None and once:
        raise SystemExit("Select only one invitation worker mode.")
    mongo = MongoDatabase(settings)
    try:
        if not await mongo.connect():
            raise SystemExit("Invitation worker database connection failed.")
        provider = build_transactional_email_provider(
            provider=settings.invitation_email_provider,
            api_key=settings.invitation_resend_api_key,
            timeout=settings.invitation_resend_timeout_seconds,
            allowed_recipients=settings.invitation_resend_allowed_recipients,
            support_email=settings.transactional_support_email,
        )
        worker = InvitationWorker(
            mongo.database,
            OtpDeliveryCipher(settings.auth_delivery_encryption_key),
            provider,
            frontend_origin=settings.cors_origins[0]
            if settings.cors_origins
            else "http://127.0.0.1:5173",
            support_email=settings.transactional_support_email,
        )
        if check_only:
            return
        if resend_delivery_id is not None:
            if not await worker.process_resend_once(resend_delivery_id):
                raise SystemExit("No eligible invitation for the selected ID.")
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
    settings = InvitationWorkerSettings()
    delivery_id = None
    if args.resend_once:
        if not sys.stdin.isatty():
            raise SystemExit("An interactive terminal is required.")
        if settings.invitation_email_provider != "resend":
            raise SystemExit("Resend is not enabled for this worker.")
        delivery_id = getpass.getpass("Selected invitation delivery ID: ")
        confirmation = input(
            "One email attempt using the configured recipient allowlist. "
            "Type SEND ONE INVITATION EMAIL to continue: "
        )
        if confirmation != "SEND ONE INVITATION EMAIL":
            raise SystemExit("Invitation email attempt was not approved.")
    try:
        asyncio.run(
            run_worker(
                settings,
                once=args.once,
                resend_delivery_id=delivery_id,
                check_only=args.check,
            )
        )
    except Exception:
        raise SystemExit("Invitation worker unavailable.") from None
    if args.check:
        print("Invitation worker database ready.")


if __name__ == "__main__":
    main()
