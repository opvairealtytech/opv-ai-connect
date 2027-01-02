"""Single command to start the OPV AI Connect API and communication worker."""

from __future__ import annotations

import argparse
import os

import uvicorn

from app.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use in-memory mock email and SMS providers for local testing.",
    )
    args = parser.parse_args()
    if args.mock:
        os.environ["AUTH_EMAIL_PROVIDER"] = "mock"
        os.environ["AUTH_SMS_PROVIDER"] = "mock"
        get_settings.cache_clear()

    settings = get_settings()
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
