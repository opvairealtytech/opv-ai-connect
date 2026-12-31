import argparse
import asyncio
import getpass
import re
import sys

from app.core.config import AuthWorkerSettings
from app.core.logging import configure_logging
from app.db.mongo import MongoDatabase
from app.integrations.otp.factory import build_email_provider, build_sms_provider
from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker


async def run_worker(
    settings: AuthWorkerSettings,
    *,
    resend_challenge_id: str | None = None,
    twofactor_challenge_id: str | None = None,
    check_only: bool = False,
) -> None:
    if (
        not check_only
        and settings.auth_email_provider == "disabled"
        and settings.auth_sms_provider == "disabled"
    ):
        raise SystemExit(
            "No delivery provider selected. Use a scoped worker or --check."
        )
    if settings.auth_sms_provider == "2factor":
        raise SystemExit("2Factor is offline only. Run the mocked provider tests.")
    if settings.auth_sms_provider in ("2factor_live", "2factor_custom_live"):
        if (
            not twofactor_challenge_id
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,64}", twofactor_challenge_id)
            or settings.environment not in ("development", "testing")
            or settings.debug
            or (
                settings.auth_sms_provider == "2factor_custom_live"
                and settings.environment != "development"
            )
        ):
            raise SystemExit(
                "Live 2Factor requires a scoped, approved one-shot SMS selection."
            )
    elif twofactor_challenge_id is not None:
        raise SystemExit("The selected provider is not live 2Factor.")
    if settings.auth_email_provider == "resend":
        if settings.environment not in ("development", "testing") or settings.debug:
            raise SystemExit(
                "Resend delivery requires a development/testing environment "
                "with DEBUG=false."
            )
        if settings.auth_sms_provider not in ("mock", "disabled"):
            raise SystemExit(
                "Resend continuous delivery requires SMS disabled or mocked."
            )
        if resend_challenge_id is not None and not re.fullmatch(
            r"[A-Za-z0-9_-]{32,64}",
            resend_challenge_id,
        ):
            raise SystemExit(
                "Resend requires a scoped pilot with a valid challenge ID."
            )
    elif resend_challenge_id is not None:
        raise SystemExit("The selected provider is not Resend.")
    if resend_challenge_id is not None and twofactor_challenge_id is not None:
        raise SystemExit("Select only one live provider per worker invocation.")
    if (
        settings.auth_sms_provider
        in (
            "2factor_live",
            "2factor_custom_live",
        )
        and check_only
    ):
        raise SystemExit("Live 2Factor readiness must use the dedicated one-shot mode.")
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
        if check_only:
            return
        if resend_challenge_id is not None:
            if not await worker.process_resend_once(resend_challenge_id):
                raise SystemExit(
                    "No eligible email delivery for the selected challenge."
                )
            return
        if twofactor_challenge_id is not None:
            if not await worker.process_twofactor_once(twofactor_challenge_id):
                raise SystemExit("No eligible SMS delivery for the selected challenge.")
            return
        await worker.run_forever()
    finally:
        await mongo.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--resend-once", action="store_true")
    modes.add_argument("--twofactor-once", action="store_true")
    modes.add_argument("--check", action="store_true")
    args = parser.parse_args()
    challenge = None
    twofactor_challenge = None
    settings = AuthWorkerSettings()
    if args.resend_once:
        if not sys.stdin.isatty():
            raise SystemExit("An interactive terminal is required.")
        challenge = getpass.getpass("Selected email challenge ID: ")
    if args.twofactor_once:
        if not sys.stdin.isatty():
            raise SystemExit("An interactive terminal is required.")
        if settings.auth_sms_provider not in (
            "2factor_live",
            "2factor_custom_live",
        ):
            raise SystemExit("Live 2Factor is not enabled for this worker.")
        twofactor_challenge = getpass.getpass("Selected SMS challenge ID: ")
        target = settings.twofactor_allowed_numbers[0]
        masked_target = f"{target[:3]}******{target[-4:]}"
        confirmation = input(
            "One SMS attempt to "
            f"{masked_target}. Type SEND ONE 2FACTOR SMS to continue: "
        )
        if confirmation != "SEND ONE 2FACTOR SMS":
            raise SystemExit("Live 2Factor attempt was not approved.")
    asyncio.run(
        run_worker(
            settings,
            resend_challenge_id=challenge,
            twofactor_challenge_id=twofactor_challenge,
            check_only=args.check,
        )
    )
    if args.check:
        print("Authentication worker database ready.")


if __name__ == "__main__":
    main()
