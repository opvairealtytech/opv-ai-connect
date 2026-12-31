"""Local settings profiles. No delivery takes place during setup or checks."""

import argparse
import asyncio
import getpass
import json
import os
import re
import secrets
import sys
import warnings
from io import StringIO
from pathlib import Path
from urllib.parse import quote, urlsplit

from cryptography.fernet import Fernet
from dotenv import dotenv_values
from pydantic import TypeAdapter, ValidationError
from pymongo.errors import PyMongoError

from app.core.config import (
    RESEND_ADDRESS,
    AuthWorkerSettings,
    InvitationWorkerSettings,
    NotificationWorkerSettings,
    Settings,
)
from app.core.v8_target import ATLAS_HOST, DEVELOPMENT
from app.db.fields import EmailAddress
from app.db.initialization import SCHEMA_KEY, SCHEMA_VERSION_COLLECTION
from app.db.mongo import MongoDatabase
from scripts import auth_delivery_worker, invitation_worker, notification_worker
from scripts import dev_replica as local
from scripts.communication_pilot import _secure_directory

ROLES: dict[str, type[Settings]] = {
    "api": Settings,
    "otp": AuthWorkerSettings,
    "invitation": InvitationWorkerSettings,
    "notification": NotificationWorkerSettings,
}
URIS = {
    "api": "MONGODB_URI",
    "otp": "AUTH_WORKER_MONGODB_URI",
    "notification": "NOTIFICATION_WORKER_MONGODB_URI",
    "invitation": "INVITATION_WORKER_MONGODB_URI",
}
SUFFIX = {
    "api": "",
    "otp": ".worker",
    "invitation": ".runtime-invitation",
    "notification": ".runtime-notification",
}
AUTH = ("AUTH_JWT_SECRET", "AUTH_OTP_SECRET", "AUTH_DELIVERY_ENCRYPTION_KEY")
MARK = "# Managed by scripts.dev_runtime"
ORIGINS = '["http://localhost:3000","http://127.0.0.1:3000"]'


class ProfileError(RuntimeError):
    """Only static labels and known setting names may reach the console."""


def require(condition: object, message: str = "Profile guard failed") -> None:
    if not condition:
        raise ProfileError(message)


def hidden(label: str) -> str:
    require(sys.stdin.isatty() and sys.stdout.isatty())
    warnings.simplefilter("error", getpass.GetPassWarning)
    value = getpass.getpass(label + " (hidden): ")
    require(value and value == value.strip() and value.isprintable())
    return value


def path_for(role: str, mock: bool) -> Path:
    return local.ROOT / (".env" + (".frontend" if mock else "") + SUFFIX[role])


def read(path: Path) -> dict[str, str]:
    require(path.is_file() and not path.is_symlink())
    return {
        k: v
        for k, v in dotenv_values(path, interpolate=False, encoding="utf-8-sig").items()
        if v is not None
    }


def clear_overrides() -> None:
    names = {name.upper() for cls in ROLES.values() for name in cls.model_fields}
    for k in list(os.environ):
        if k.upper() in names or k.upper().startswith(
            (
                "MONGODB_",
                "AUTH_",
                "RESEND_",
                "TWOFACTOR_",
                "INVITATION_",
                "NOTIFICATION_",
                "OPV_",
            )
        ):
            os.environ.pop(k)


def settings(role: str, values: dict[str, str]) -> Settings:
    allowed = {name.upper() for name in ROLES[role].model_fields} | {URIS[role]}
    require(set(values) <= allowed, f"{role}: unexpected environment field")
    clear_overrides()
    os.environ.update(values)
    try:
        return ROLES[role](_env_file=None)
    finally:
        clear_overrides()


def atlas_uris() -> dict[str, str]:
    seen = set()
    result = {}
    for role in ROLES:
        user = hidden(role + " development Atlas username")
        require(
            re.fullmatch(r"[A-Za-z0-9_-]{1,100}", user)
            and user not in seen
            and "migration" not in user.lower()
        )
        seen.add(user)
        password = hidden(role + " development Atlas password")
        result[role] = (
            f"mongodb+srv://{user}:{quote(password, safe='')}@{ATLAS_HOST}/"
            "?retryWrites=true&w=majority&tls=true"
        )
    return result


def validate(
    role: str,
    values: dict[str, str],
    mock: bool,
    *,
    allow_atlas: bool = False,
    allow_provider_credentials: bool = False,
) -> Settings:
    field = URIS[role]
    for key in (field, "MONGODB_DATABASE", "AUTH_ENABLED", "MONGODB_ENABLED", *AUTH):
        require(values.get(key), f"{role}: {key} missing or empty")
    require(
        set(values).intersection(URIS.values()) == {field},
        f"{role}: unexpected database URI field alongside {field}",
    )
    if not allow_provider_credentials:
        require(
            not any(
                k.endswith("_API_KEY") or k.startswith("TWOFACTOR_") for k in values
            ),
            f"{role}: provider credentials or live flags found in base profile",
        )
    if mock:
        for key in (
            "AUTH_EMAIL_PROVIDER",
            "AUTH_SMS_PROVIDER",
            "INVITATION_EMAIL_PROVIDER",
            "NOTIFICATION_EMAIL_PROVIDER",
        ):
            require(values.get(key, "mock") == "mock", f"{role}: {key} must be mock")
    for key in AUTH[:2]:
        require(len(values[key]) >= 32, f"{role}: {key} is too short")
    require(
        values[AUTH[0]] != values[AUTH[1]],
        f"{role}: AUTH_JWT_SECRET and AUTH_OTP_SECRET must differ",
    )
    try:
        uri = urlsplit(values[field])
        require(
            Settings._valid_mongodb_uri(values[field]),
            f"{role}: {field} invalid URI or TLS options",
        )
        config = settings(role, values)
    except ValidationError as exc:
        location = exc.errors(include_input=False, include_context=False)[0]["loc"]
        label = str(location[0]).upper() if location else ""
        known = {k.upper() for k in ROLES[role].model_fields} | {field}
        raise ProfileError(
            f"{role}: invalid {label if label in known else 'settings combination'}"
        ) from None
    except ValueError:
        raise ProfileError(f"{role}: invalid {field} or settings format") from None
    for key, ok in (
        ("ENVIRONMENT", config.environment == "development"),
        ("DEBUG", not config.debug),
        ("MONGODB_ENABLED", config.mongodb_enabled),
        ("AUTH_ENABLED", config.auth_enabled),
        ("HOST", config.host == "127.0.0.1"),
    ):
        require(ok, f"{role}: {key} incompatible with development")
    if uri.scheme == "mongodb+srv":
        require(not mock, f"{role}: {field} cannot target Atlas in mock mode")
        require(
            allow_atlas,
            f"{role}: {field} targets Atlas. Use check-atlas for readiness.",
        )
        require(uri.hostname == ATLAS_HOST, f"{role}: {field} unexpected Atlas cluster")
        require(
            config.mongodb_database == DEVELOPMENT,
            f"{role}: MONGODB_DATABASE must be the approved development database",
        )
        require(
            uri.username
            and uri.password
            and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", uri.username)
            and "migration" not in uri.username.lower(),
            f"{role}: {field} requires a scoped runtime identity",
        )
        require(
            uri.path == "/"
            and not uri.fragment
            and uri.query == "retryWrites=true&w=majority&tls=true",
            f"{role}: {field} unexpected Atlas URI path or options",
        )
    else:
        name = local.DATABASES[int(mock)]
        require(
            config.mongodb_database == name,
            f"{role}: MONGODB_DATABASE mismatches local profile",
        )
        require(
            uri.username == name + "_" + role
            and uri.password
            and values[field] == local.uri(name + "_" + role, uri.password),
            f"{role}: {field} local identity, endpoint or TLS settings mismatch",
        )
    expected = (
        ("mock", "mock")
        if mock
        else (
            ("resend", "2factor_custom_live")
            if role == "api"
            else ("disabled", "disabled")
        )
    )
    require(
        config.auth_email_provider == expected[0],
        f"{role}: AUTH_EMAIL_PROVIDER mismatch",
    )
    require(
        config.auth_sms_provider == expected[1], f"{role}: AUTH_SMS_PROVIDER mismatch"
    )
    if mock:
        require(config.port == 8001, "Mock PORT must be 8001")
        require(
            config.cors_origins == tuple(json.loads(ORIGINS)),
            "Mock CORS_ORIGINS mismatch",
        )
    return config


def render(original: str, changes: dict[str, str]) -> str:
    result = []
    pending = changes.copy()
    for line in original.splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Z0-9_]+)\s*=", line)
        if match and match[1] in changes:
            k = match[1]
            line = f"{k}={pending.pop(k)}"
        result.append(line)
    for key, value in pending.items():
        require("\n" not in value and "\r" not in value)
        result.append(f"{key}={value}")
    if MARK not in result:
        result.append(MARK)
    return "\n".join(result) + "\n"


def install(mock: bool, atlas: bool = False) -> None:
    require(not (mock and atlas))
    _secure_directory(local.PRIVATE)
    api = path_for("api", mock)
    source = read(api) if api.exists() else {}
    if mock and not api.exists():
        source = {
            AUTH[0]: secrets.token_urlsafe(48),
            AUTH[1]: secrets.token_urlsafe(48),
            AUTH[2]: Fernet.generate_key().decode("ascii"),
        }
    require(all(source.get(k) for k in AUTH))
    if not mock and not atlas:
        current = source.get("MONGODB_URI", "")
        require(
            not current or "<" in current or urlsplit(current).hostname == "127.0.0.1"
        )
    urls = atlas_uris() if atlas else local.local_uris(local.DATABASES[int(mock)])
    common = {k: source[k] for k in AUTH}
    common.update(
        ENVIRONMENT="development",
        DEBUG="false",
        AUTH_ENABLED="true",
        MONGODB_ENABLED="true",
        MONGODB_DATABASE=DEVELOPMENT if atlas else local.DATABASES[int(mock)],
        CORS_ORIGINS=ORIGINS if mock else source.get("CORS_ORIGINS", ORIGINS),
        HOST="127.0.0.1",
        PORT="8001" if mock else source.get("PORT", "8000"),
        AUTH_EMAIL_PROVIDER="mock" if mock else "disabled",
        AUTH_SMS_PROVIDER="mock" if mock else "disabled",
        AUTH_EMAIL_FROM=RESEND_ADDRESS,
        AUTH_SMS_ALLOWED_COUNTRIES='["IN"]',
        AUTH_SMS_CIRCUIT_BREAKER_ENABLED="true",
    )
    for k, v in source.items():
        if k.startswith(
            (
                "AUTH_OTP_",
                "AUTH_SMS_HOURLY_",
                "AUTH_SMS_DAILY_",
                "AUTH_SMS_GLOBAL_",
                "AUTH_RATE_LIMIT_",
                "AUTH_DELIVERY_",
            )
        ) or k in ("TRANSACTIONAL_SUPPORT_EMAIL", "AUTH_TERMS_VERSION"):
            common[k] = v
    if atlas:
        common["TRANSACTIONAL_SUPPORT_EMAIL"] = TypeAdapter(
            EmailAddress
        ).validate_python(hidden("Approved support mailbox"))
    files = {}
    for role in ROLES:
        path = path_for(role, mock)
        original = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        require(not original or MARK in original or (role == "api" and not mock))
        changes = {**common, URIS[role]: urls[role]}
        if role == "api" and not mock:
            for k in AUTH:
                del changes[k]
            changes.update(
                AUTH_EMAIL_PROVIDER="resend", AUTH_SMS_PROVIDER="2factor_custom_live"
            )
        if role == "otp" and not mock:
            changes["AUTH_DELIVERY_MAX_ATTEMPTS"] = "1"
        text = render(original, changes)

        parsed = {
            k: v
            for k, v in dotenv_values(stream=StringIO(text), interpolate=False).items()
            if v is not None
        }
        require(all(parsed[k] == source[k] for k in AUTH))
        validate(role, parsed, mock, allow_atlas=atlas)
        files[path] = text
    for path, text in files.items():
        local.save(path, text)
    print("Profile configured. Existing authentication keys retained.")


async def check(mock: bool, atlas: bool = False) -> None:
    require(not (mock and atlas), "check-atlas cannot use --mock")
    profiles = {}
    baseline: dict[str, str] = {}
    users = set()
    remote = None
    # Validate every role before any network access, even for check-atlas.
    for role in ROLES:
        try:
            values = read(path_for(role, mock))
        except (OSError, ProfileError):
            raise ProfileError(
                f"{role}: profile file missing or inaccessible"
            ) from None
        profiles[role] = validate(role, values, mock, allow_atlas=not mock)
        uri = urlsplit(values[URIS[role]])
        if remote is None:
            remote = uri.scheme == "mongodb+srv"
        require(
            remote == (uri.scheme == "mongodb+srv"),
            f"{role}: {URIS[role]} targets a different profile",
        )
        require(
            uri.username not in users,
            f"{role}: {URIS[role]} reuses a database identity",
        )
        users.add(uri.username)
        for key in AUTH:
            require(
                baseline.setdefault(key, values[key]) == values[key],
                f"{role}: {key} differs from API",
            )
    if remote and not atlas:
        print(
            "Atlas configuration valid for all four profiles. Offline only. "
            "Run python -m scripts.dev_runtime check-atlas for database readiness."
        )
        return
    require(
        remote == atlas,
        "check-atlas requires Atlas profiles. Use check for local MongoDB.",
    )
    for role, config in profiles.items():
        db = MongoDatabase(config)
        try:
            require(
                await db.connect(),
                f"{role}: {URIS[role]} connection failed (check DNS, TLS and auth)",
            )
            collection = {
                "api": SCHEMA_VERSION_COLLECTION,
                "otp": "auth_otp_delivery_outbox",
                "notification": "notification_outbox",
                "invitation": "organization_invitation_outbox",
            }[role]
            if role == "api":
                marker = await db.database[collection].find_one(
                    {"_id": SCHEMA_KEY}, {"version": 1}
                )
                version = marker.get("version") if marker else None
                require(
                    type(version) is int and version >= 8,
                    "api: schema version missing or below required V8",
                )
                print(f"Communication schema V{version} compatible (minimum V8).")
            else:
                await db.database[collection].find_one(
                    {"_id": "__readiness__"}, {"_id": 1}
                )
            print(role, "configuration, TLS and database read ready")
        except PyMongoError:
            raise ProfileError(
                f"{role}: read failed. Check {URIS[role]} and read grants."
            ) from None
        finally:
            await db.close()


def live(role: str, channel: str) -> None:
    values = read(path_for(role, False))
    validate(role, values, False, allow_atlas=True)
    require(channel != "sms" or role == "otp")
    if role != "otp":
        require(values.get("TRANSACTIONAL_SUPPORT_EMAIL"))
        require(not (local.ROOT / f".env.{role}-worker").exists())
    if channel == "sms":
        number = hidden("Approved +91 mobile")
        require(re.fullmatch(r"\+91[6-9][0-9]{9}", number))
        require(hidden("Repeat approved mobile") == number)
        require(
            input(
                "Confirm compatible account and approved OPV_PRORTAL. Type APPROVED: "
            )
            == "APPROVED"
        )
        values.update(
            AUTH_SMS_PROVIDER="2factor_custom_live",
            TWOFACTOR_TEMPLATE_NAME="OPV_PRORTAL",
            TWOFACTOR_ALLOWED_NUMBERS=json.dumps([number]),
            TWOFACTOR_LIVE_ENABLED="true",
            TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED="true",
            TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED="true",
            TWOFACTOR_API_KEY=hidden("2Factor key"),
        )
    else:
        address = TypeAdapter(EmailAddress).validate_python(
            hidden("Approved lowercase email")
        )
        require(
            address == address.casefold()
            and "*" not in address
            and hidden("Repeat approved email") == address
        )
        prefix = "" if role == "otp" else role.upper() + "_"
        values[prefix + "RESEND_ALLOWED_RECIPIENTS"] = json.dumps([address])
        values[prefix + "RESEND_API_KEY"] = hidden("Resend worker key")
        values[("AUTH_" if role == "otp" else prefix) + "EMAIL_PROVIDER"] = "resend"
        if role == "otp":
            require(input("Type SEND ONE EMAIL to confirm: ") == "SEND ONE EMAIL")
    config = settings(role, values)
    require(config.environment == "development" and not config.debug)
    # Delegate challenge selection and final approval to the original CLI.
    os.environ.update(values)
    sys.argv = ["worker", "--twofactor-once" if channel == "sms" else "--resend-once"]
    try:
        {
            "otp": auth_delivery_worker,
            "notification": notification_worker,
            "invitation": invitation_worker,
        }[role].main()
    finally:
        clear_overrides()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "local",
            "atlas",
            "check",
            "check-atlas",
            "run",
            "email",
            "sms",
            "support",
            "start",
        ],
    )
    parser.add_argument("role", nargs="?", choices=tuple(ROLES), default="api")
    parser.add_argument("--mock", action="store_true")
    args = parser.parse_args()
    require(Path.cwd() == local.ROOT)
    clear_overrides()
    if args.action == "support":
        require(not args.mock)
        address = TypeAdapter(EmailAddress).validate_python(
            hidden("Approved public support mailbox")
        )
        paths = [path_for(role, False) for role in ROLES]
        require(all(MARK in path.read_text(encoding="utf-8") for path in paths))
        for path in paths:
            local.save(
                path,
                render(
                    path.read_text(encoding="utf-8"),
                    {"TRANSACTIONAL_SUPPORT_EMAIL": address},
                ),
            )
        print("Support mailbox configured.")
    elif args.action in ("local", "atlas"):
        install(args.mock, args.action == "atlas")
    elif args.action.startswith("check"):
        asyncio.run(check(args.mock, args.action == "check-atlas"))
    elif args.action == "start":
        import subprocess
        import time
        import urllib.request

        roles = ("api", "otp", "notification", "invitation")
        processes: list[subprocess.Popen[bytes]] = []
        try:
            for role in roles:
                processes.append(
                    subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "scripts.dev_runtime",
                            "run",
                            role,
                            "--mock",
                        ],
                        cwd=local.ROOT,
                        env=os.environ.copy(),
                    )
                )
                time.sleep(0.5)
            port = 8001
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/v1/health",
                        timeout=2,
                    ) as response:
                        if response.status == 200:
                            print("Unified mock runtime ready on port 8001.")
                            break
                except Exception:
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError("Unified runtime health check timed out")
            while all(process.poll() is None for process in processes):
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            for process in processes:
                if process.poll() is None:
                    process.terminate()
            for process in processes:
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
            print("Unified runtime stopped.")
    elif args.action == "run":
        values = read(path_for(args.role, args.mock))
        if not args.mock:
            provider_fields = {
                "otp": (
                    "RESEND_API_KEY",
                    "RESEND_ALLOWED_RECIPIENTS",
                    "AUTH_EMAIL_PROVIDER",
                ),
                "notification": (
                    "NOTIFICATION_RESEND_API_KEY",
                    "NOTIFICATION_RESEND_ALLOWED_RECIPIENTS",
                    "NOTIFICATION_EMAIL_PROVIDER",
                ),
                "invitation": (
                    "INVITATION_RESEND_API_KEY",
                    "INVITATION_RESEND_ALLOWED_RECIPIENTS",
                    "INVITATION_EMAIL_PROVIDER",
                ),
            }[args.role]
            key_name, allowlist_name, provider_name = provider_fields
            if key_name in os.environ:
                values[key_name] = os.environ[key_name]
            if allowlist_name in os.environ:
                values[allowlist_name] = os.environ[allowlist_name]
            if os.environ.get(provider_name) == "resend":
                values[provider_name] = "resend"
        config = validate(
            args.role,
            values,
            args.mock,
            allow_atlas=True,
            allow_provider_credentials=not args.mock,
        )
        if args.role == "api":
            import uvicorn

            from app.main import create_app

            uvicorn.run(
                create_app(config), host=config.host, port=config.port, access_log=False
            )
        elif args.mock and isinstance(config, AuthWorkerSettings):
            asyncio.run(auth_delivery_worker.run_worker(config))
        elif args.mock and isinstance(config, NotificationWorkerSettings):
            asyncio.run(notification_worker.run_worker(config))
        elif args.mock and isinstance(config, InvitationWorkerSettings):
            asyncio.run(invitation_worker.run_worker(config))
        elif isinstance(config, AuthWorkerSettings):
            require(
                config.auth_email_provider == "resend",
                "otp: continuous live mode requires Resend",
            )
            require(
                config.auth_sms_provider in ("mock", "disabled"),
                "otp: continuous live SMS is disabled",
            )
            asyncio.run(auth_delivery_worker.run_worker(config))
        elif isinstance(config, NotificationWorkerSettings):
            require(
                config.notification_email_provider == "resend",
                "notification: continuous live mode requires Resend",
            )
            asyncio.run(notification_worker.run_worker(config))
        elif isinstance(config, InvitationWorkerSettings):
            require(
                config.invitation_email_provider == "resend",
                "invitation: continuous live mode requires Resend",
            )
            asyncio.run(invitation_worker.run_worker(config))
        else:
            raise RuntimeError
    else:
        require(not args.mock and args.role != "api")
        live(args.role, args.action)


if __name__ == "__main__":
    try:
        main()
    except ProfileError as exc:
        raise SystemExit(f"Runtime stopped safely. {exc}") from None
    except (Exception, KeyboardInterrupt):
        raise SystemExit(
            "Runtime stopped safely. No sensitive details displayed."
        ) from None
