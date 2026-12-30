"""Interactive COM-4E registration verification. One scoped submission per channel."""

import asyncio
import getpass
import logging
import os
import re
import subprocess
import sys
import warnings
from collections import Counter
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from typing import Any

from fastapi.testclient import TestClient
from pydantic import HttpUrl, TypeAdapter, ValidationError

from app.core.config import AuthWorkerSettings, Settings
from app.db.fields import DisplayName, EmailAddress, PhoneNumber
from app.integrations.otp.factory import build_email_provider, build_sms_provider
from app.main import create_app
from app.modules.auth.schemas import RegistrationEmailOtpRequest
from scripts import communication_pilot as pilot
from scripts.auth_delivery_worker import run_worker

PROVIDER = "2factor_custom_live"
REGISTER = "/api/v1/auth/register/"
SCOPES = {
    f"sms_{k}_{p}" for k in ("dest", "acct", "global") for p in ("hourly", "daily")
}


def require(ok: object) -> None:
    if not ok:
        raise RuntimeError("Pilot check failed")


def secret(label: str, pattern: str) -> str:
    require(sys.stdin.isatty() and sys.stdout.isatty())
    warnings.simplefilter("error", getpass.GetPassWarning)
    value = getpass.getpass(label + ": ")
    require(re.fullmatch(pattern, value))
    return value


MOBILE_PATTERN = r"\+91[6-9][0-9]{9}"
MOBILE_HINT = (
    "Enter +91 followed by 10 digits starting with 6, 7, 8 or 9 "
    "(+91XXXXXXXXXX). No internal spaces or hyphens."
)


class PilotFailure(RuntimeError):
    """Only fixed stage labels may be displayed to the operator."""


@contextmanager
def stage(label: str) -> Iterator[None]:
    try:
        yield
    except PilotFailure:
        raise
    except Exception:
        raise PilotFailure(f"{label} failed.") from None


def field(label: str, schema: Any, pattern: str, hint: str) -> str:
    # Only registration fields may be corrected. Never loop over a request,
    # provider call, OTP, authorization phrase or credential.
    adapter: TypeAdapter[Any] = TypeAdapter(schema)
    while True:
        value = secret(label, r"(?s).*").strip()
        if re.fullmatch(pattern, value):
            try:
                adapter.validate_python(value)
                return value
            except ValidationError:
                pass
        print(f"Invalid {label.lower()}. {hint}")


def confirm(label: str, expected: str) -> None:
    while secret("Re-enter approved " + label, r"(?s).*").strip() != expected:
        print(
            f"The {label} entries differ. Re-enter the original or cancel with Ctrl+C."
        )


def configure(role: str, *, mail: bool = False) -> None:
    env = pilot._runtime_environment(
        role,
        pilot._read_credentials(),
        email_provider="resend" if mail else "disabled",
        sms_provider="disabled" if mail and role == "worker" else PROVIDER,
    )
    os.environ.clear()
    os.environ.update(env)


def worker(*, mail: bool = False) -> None:
    configure("worker", mail=mail)
    # Windows getpass reads the console directly. stdin is a private pipe.
    require(sys.platform == "win32" and sys.stdin is sys.__stdin__)
    warnings.simplefilter("error", getpass.GetPassWarning)
    if mail:
        address = sys.stdin.readline().strip()
        require(address == address.casefold() and "*" not in address)
        require(
            getpass.getpass(
                "Confirm previously approved email. Type SEND ONE EMAIL (hidden): "
            )
            == "SEND ONE EMAIL"
        )
        settings = AuthWorkerSettings(
            _env_file=None,
            auth_delivery_max_attempts=1,
            resend_allowed_recipients=(address,),
            resend_api_key=getpass.getpass("Resend API key: "),
        )
        require(build_email_provider(settings))
    else:
        mobile = sys.stdin.readline().strip()
        require(re.fullmatch(MOBILE_PATTERN, mobile))
        require(
            getpass.getpass(
                f"Confirm compatible account, OPV_PRORTAL and +91******{mobile[-4:]}. "
                "Type SEND ONE 2FACTOR SMS (hidden): "
            )
            == "SEND ONE 2FACTOR SMS"
        )
        key = getpass.getpass("2Factor API key: ")
        settings = AuthWorkerSettings(
            _env_file=None,
            auth_delivery_max_attempts=1,
            twofactor_template_name="OPV_PRORTAL",
            twofactor_api_key=key,
            twofactor_allowed_numbers=(mobile,),
            twofactor_live_enabled=True,
            twofactor_account_compatibility_confirmed=True,
            twofactor_template_approval_confirmed=True,
        )
        require(build_sms_provider(settings))
    print("ready", flush=True)
    challenge = sys.stdin.readline().strip()
    require(re.fullmatch(r"[A-Za-z0-9_-]{32,64}", challenge))
    if mail:
        asyncio.run(run_worker(settings, resend_challenge_id=challenge))
    else:
        asyncio.run(run_worker(settings, twofactor_challenge_id=challenge))


def quotas(db: Any) -> Counter[str]:
    totals: Counter[str] = Counter()
    for row in db.auth_rate_limits.find(
        {"scope": {"$in": list(SCOPES)}}, {"scope": 1, "count": 1}
    ):
        totals[row["scope"]] += row["count"]
    return totals


def verify(api: TestClient, challenge: str, code: str, bearer: str = "") -> Any:
    return api.post(
        REGISTER + "verify-otp",
        json={"challenge_id": challenge, "code": code},
        headers={"Authorization": "Bearer " + bearer} if bearer else {},
    )


@contextmanager
def ready_worker(
    recipient: str, *, mail: bool = False
) -> Iterator[subprocess.Popen[str]]:
    # The worker reads its own key from the Windows console, never from the API.
    env = pilot._runtime_environment(
        "worker",
        pilot._read_credentials(),
        email_provider="resend" if mail else "disabled",
        sms_provider="disabled" if mail else PROVIDER,
    )
    with subprocess.Popen(
        [
            sys.executable,
            "-m",
            "scripts.sms_pilot",
            "--mail-worker" if mail else "--worker",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        env={**env, "PYTHONIOENCODING": "utf-8"},
    ) as proc:
        try:
            if proc.stdin is None or proc.stdout is None:
                raise RuntimeError
            print(recipient, file=proc.stdin, flush=True)
            require(proc.stdout.readline().strip() == "ready")
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()


def deliver(
    api: TestClient,
    db: Any,
    proc: subprocess.Popen[str],
    payload: dict[str, Any],
    bearer: str = "",
    user_id: Any = None,
) -> str:
    channel = payload["channel"]
    name = "Email" if channel == "email" else "SMS"
    with stage(f"{name} challenge request or outbox selection"):
        require(proc.poll() is None and proc.stdin is not None)
        print(f"Requesting one {channel} code.")
        request = api.post(
            REGISTER + "request-otp",
            json=payload,
            headers={"Authorization": "Bearer " + bearer} if bearer else {},
        )
        require(request.status_code == 202)
        challenge = str(request.json()["challenge_id"])
        require(re.fullmatch(r"[A-Za-z0-9_-]{32,64}", challenge))
        target = {
            "challenge_id": challenge,
            "channel": channel,
            "purpose": "registration_" + channel,
        }
        outbox = db.auth_otp_delivery_outbox
        status = "pending_resolution" if channel == "email" else "pending_delivery"
        require(
            outbox.find_one(
                {**target, "user_id": user_id, "status": status}, {"_id": 1}
            )
        )
    with stage(f"{name} worker submission (outcome unconfirmed)"):
        print(challenge, file=proc.stdin, flush=True)
        require(proc.wait(timeout=35) == 0)
    with stage(f"{name} submission status or outbox cleanup"):
        require(
            outbox.find_one(
                {
                    **target,
                    "status": "sent",
                    "delivery_attempts": 1,
                    "encrypted_code": None,
                    "encrypted_identity": None,
                    "encrypted_registration": None,
                    "otp_digest": None,
                },
                {"_id": 1},
            )
        )
    print(f"{channel} submission accepted and encrypted outbox cleared.")
    return challenge


def registration(mobile: str) -> RegistrationEmailOtpRequest:
    address = field(
        "Previously approved lowercase email",
        EmailAddress,
        r"[^\s*A-Z]+@[^\s*A-Z]+",
        "Enter one lowercase email address.",
    )
    require(address == address.casefold())
    confirm("email", address)
    confirm("+91 mobile", mobile)
    first = field("First name", DisplayName, r".+", "Enter 1 to 200 characters.")
    last = field("Last name", DisplayName, r".+", "Enter 1 to 200 characters.")
    site = field(
        "Company website", HttpUrl, r"https?://\S+", "Include https:// or http://."
    )
    require(
        input("India, marketing off. Type ACCEPT to accept registration terms: ")
        == "ACCEPT"
    )
    details = RegistrationEmailOtpRequest.model_validate(
        dict(
            first_name=first,
            last_name=last,
            email=address,
            phone_number=mobile,
            country_code="IN",
            company_website=site,
            marketing_consent=False,
            terms_accepted=True,
        )
    )
    require(details.email == address and details.phone_number == mobile)
    return details


def email_token(api: TestClient, challenge: str) -> str:
    email = verify(api, challenge, secret("Email OTP", r"[0-9]{6}"))
    require(
        email.status_code == 200
        and email.json()["onboarding_status"] == "pending_phone_verification"
    )
    bearer = email.json()["access_token"]
    if not isinstance(bearer, str) or not bearer:
        raise RuntimeError
    return bearer


def run(api: TestClient, db: Any, *, fresh: bool = False) -> None:
    print(MOBILE_HINT)
    with stage("Mobile input (use an interactive terminal for hidden entry)"):
        mobile = field("Approved mobile", PhoneNumber, MOBILE_PATTERN, MOBILE_HINT)
    match: dict[str, Any] = {
        "phone_number": mobile,
        "status": "pending",
        "email_verified_at": {"$ne": None},
        "phone_verified_at": None,
        "onboarding_status": "pending_phone_verification",
    }
    with ExitStack() as workers:
        if fresh:
            with stage("Registration input or terms acceptance"):
                details = registration(mobile)
            with stage("Fresh registration eligibility and quota check"):
                match["normalized_email"] = details.email
                require(
                    db.users.find_one(
                        {
                            "$or": [
                                {"normalized_email": details.email},
                                {"phone_number": mobile},
                            ]
                        },
                        {"_id": 1},
                    )
                    is None
                )
                before = quotas(db)
            with stage("Email worker setup (check confirmation and key format)"):
                mail = workers.enter_context(ready_worker(details.email, mail=True))
            with stage("SMS worker setup (check confirmation and key format)"):
                sms = workers.enter_context(ready_worker(mobile))
                require(sms.poll() is None)
            print("Both workers configured. Verifier ready.")
            challenge = deliver(api, db, mail, details.model_dump(mode="json"))
            with stage("Email OTP verification"):
                bearer = email_token(api, challenge)
        else:
            with stage("Existing registration input or verification"):
                mode = input("Type EMAIL or BEARER: ")
                require(mode in ("EMAIL", "BEARER"))
                bearer = (
                    email_token(
                        api, secret("Email challenge ID", r"[A-Za-z0-9_-]{32,64}")
                    )
                    if mode == "EMAIL"
                    else secret("Registration bearer", r"[A-Za-z0-9_.-]+")
                )
                before = quotas(db)
        with stage("Verified registration and recipient match"):
            user = db.users.find_one(match, {"_id": 1})
            require(user)
        if not fresh:
            with stage("SMS worker setup"):
                sms = workers.enter_context(ready_worker(mobile))
        challenge = deliver(api, db, sms, {"channel": "phone"}, bearer, user["_id"])
    print("Worker exited. Enter the code only from the received SMS.")
    with stage("SMS OTP verification"):
        code = secret("SMS OTP", r"[0-9]{6}")
        result = verify(api, challenge, code, bearer)
        require(
            result.status_code == 200
            and result.json()["onboarding_status"] == "completed"
        )
    with stage("Activation, onboarding or OTP consumption check"):
        require(
            db.users.find_one(
                {
                    **user,
                    "status": "active",
                    "onboarding_status": "completed",
                    "phone_verified_at": {"$ne": None},
                },
                {"_id": 1},
            )
        )
        require(
            db.auth_otp_active_challenges.find_one(
                {
                    "challenge_id": challenge,
                    "user_id": user["_id"],
                    "purpose": "registration_phone",
                    "consumed_at": {"$ne": None},
                },
                {"_id": 1},
            )
        )
    print("OTP verified. Account active and onboarding completed.")
    with stage("Replay rejection check"):
        replay = verify(api, challenge, code, bearer)
        require(
            replay.status_code in (400, 401) and "access_token" not in replay.json()
        )
    print("Replay rejected.")
    with stage("SMS quota accounting"):
        require(quotas(db) == before + Counter(SCOPES))
    print("Outbox cleared. All six SMS counters increased by one.")


def main() -> None:
    logging.disable(logging.CRITICAL)
    args = sys.argv[1:]
    if args in (["--worker"], ["--mail-worker"]):
        worker(mail=args == ["--mail-worker"])
        return
    require(args in ([], ["--fresh"]))
    fresh = args == ["--fresh"]
    configure("api", mail=fresh)
    with (
        pilot._client("api", pilot._read_credentials()) as client,
        TestClient(
            create_app(Settings(_env_file=None)),
            follow_redirects=False,
            base_url="https://127.0.0.1",
            client=("127.0.0.1", 50000),
        ) as api,
    ):
        try:
            run(api, client[pilot.DATABASE_NAME], fresh=fresh)
        finally:
            api.cookies.clear()


if __name__ == "__main__":
    try:
        main()
    except PilotFailure as failure:
        sys.exit(str(failure))
    except KeyboardInterrupt:
        sys.exit("Pilot cancelled. Check delivery status before restarting.")
    except (Exception, SystemExit):
        sys.exit("Pilot setup, worker or shutdown failed. Check local pilot readiness.")
    finally:
        os.environ.clear()
