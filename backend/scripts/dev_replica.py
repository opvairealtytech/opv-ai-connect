"""Provision only the dedicated, TLS-authenticated loopback development replica."""

import asyncio
import json
import secrets
from pathlib import Path
from urllib.parse import quote

from pymongo import AsyncMongoClient

from app.db.initialization import (
    SCHEMA_KEY,
    SCHEMA_VERSION_COLLECTION,
    initialize_database,
)
from app.db.migration_v7 import migrate_v7
from app.db.migration_v8 import migrate_v8
from app.db.migration_v9 import migrate_v9
from app.db.migration_v10 import migrate_v10
from app.db.migration_v11 import migrate_v11
from scripts import communication_pilot as pilot

ROOT = pilot.BACKEND
PRIVATE = ROOT / ".docker" / "dev-runtime"
TLS = PRIVATE / "tls"
DATABASES = ("opv_runtime_dev", "opv_frontend_mock")
CONTAINER = "opv-dev-runtime-rs"
LOCAL = "127.0.0.1:27020"
BOOT = "runtime_setup"
READ = ("find",)
UPDATE = ("find", "update")
WRITE = ("find", "insert", "update")
ACCESS = {
    "api": {
        **pilot._API_ACTIONS,
        "auth_contact_change_challenges": WRITE,
        "notification_outbox": ("find", "insert", "update"),
        "provider_webhook_events": ("find", "insert"),
        "organizations": WRITE,
        "memberships": WRITE,
        "roles": WRITE,
        "organization_creation_requests": WRITE,
        "audit_logs": ("find", "insert"),
        "organization_invitations": WRITE,
        "organization_invitation_outbox": WRITE,
    },
    "otp": {**pilot._WORKER_ACTIONS, "auth_contact_change_challenges": READ},
    "notification": {
        "auth_contact_change_challenges": READ,
        "notification_outbox": UPDATE,
        "auth_audit_events": ("insert",),
        "auth_rate_limits": WRITE,
    },
    "invitation": {
        "organization_invitations": READ,
        "organization_invitation_outbox": UPDATE,
        "organizations": READ,
        "memberships": READ,
        "users": READ,
        "roles": READ,
        "audit_logs": ("insert",),
    },
}


def save(path: Path, content: str) -> None:
    if path.is_symlink() or path.is_junction():
        raise RuntimeError("Unexpected link")
    tmp = PRIVATE / (secrets.token_hex(12) + ".tmp")
    try:
        pilot._write_private(tmp, content.encode("utf-8"))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def uri(user: str, password: str) -> str:
    return (
        f"mongodb://{quote(user, safe='')}:{quote(password, safe='')}@{LOCAL}/"
        "?authSource=admin&replicaSet=rs0&directConnection=true&tls=true&tlsCAFile="
        + quote(str(TLS / "ca.pem"), safe="")
    )


def start() -> None:
    pilot._secure_directory(PRIVATE)
    pilot._generate_certificates(TLS)
    pilot._docker(
        "compose",
        "--env-file",
        "NUL",
        "--project-name",
        "opv-dev-runtime",
        "-f",
        "docker-compose.dev-runtime.yml",
        "up",
        "--pull",
        "never",
        "--detach",
        "--wait",
        "--wait-timeout",
        "90",
    )
    info = json.loads(pilot._docker("inspect", CONTAINER))[0]
    if info["Config"]["Labels"][
        "com.docker.compose.project"
    ] != "opv-dev-runtime" or info["HostConfig"]["PortBindings"].get("27017/tcp") != [
        {"HostIp": "127.0.0.1", "HostPort": "27020"}
    ]:
        raise RuntimeError("Container isolation")


def bootstrap(password: str) -> None:
    # Localhost exception is used once. No admin password in argv, logs or Compose.
    script = """
const admin = db.getSiblingDB("admin");
if (!admin.hello().setName) {
    rs.initiate({_id:"rs0",members:[{_id:0,host:"127.0.0.1:27017"}]});
}
for(let i=0;i<60&&!admin.hello().isWritablePrimary;i++) sleep(500);
if(!admin.hello().isWritablePrimary) throw new Error("No primary");
admin.createUser({user:"runtime_setup",pwd:SECRET,roles:[{role:"root",db:"admin"}]});
""".replace("SECRET", json.dumps(password))
    pilot._docker(
        "exec",
        "-i",
        CONTAINER,
        "mongosh",
        "--quiet",
        "--tls",
        "--tlsCAFile",
        "/run/dev-runtime/ca.pem",
        "--host",
        "127.0.0.1",
        input_text=script,
    )


async def initialize(values: dict[str, str]) -> None:
    async with AsyncMongoClient[dict[str, object]](
        uri(BOOT, values[BOOT]), tz_aware=True, serverSelectionTimeoutMS=5000
    ) as client:
        for name in DATABASES:
            db = client[name]
            marker = await db[SCHEMA_VERSION_COLLECTION].find_one({"_id": SCHEMA_KEY})
            version = int(str(marker["version"])) if marker else 0
            if version not in (0, 6, 7, 8, 9, 10, 11):
                raise RuntimeError("Unexpected local schema")
            if not version:
                await initialize_database(db, apply=True)
            if version <= 6:
                await migrate_v7(db)
            await migrate_v8(db)
            if version <= 8:
                await migrate_v9(db, confirm_target=db.name, atlas=True)
            if version <= 9:
                await migrate_v10(db, confirm_target=db.name, atlas=True)
            if version <= 10:
                await migrate_v11(db, confirm_target=db.name, atlas=True)
            for role, grants in ACCESS.items():
                username = f"{name}_{role}"
                privileges = [
                    {
                        "resource": {"db": name, "collection": collection},
                        "actions": list(actions),
                    }
                    for collection, actions in grants.items()
                ]
                if not (await db.command("rolesInfo", username))["roles"]:
                    await db.command(
                        "createRole", username, privileges=privileges, roles=[]
                    )
                if not (await client.admin.command("usersInfo", username))["users"]:
                    await client.admin.command(
                        "createUser",
                        username,
                        pwd=values[username],
                        roles=[{"role": username, "db": name}],
                    )
        await client.admin.command("dropUser", BOOT)


def setup() -> None:
    start()
    path = PRIVATE / "local-users.json"
    if not path.exists():
        values = {
            f"{db}_{role}": secrets.token_urlsafe(36)
            for db in DATABASES
            for role in ACCESS
        }
        values[BOOT] = secrets.token_urlsafe(36)
        save(path, json.dumps(values))
    else:
        values = json.loads(path.read_text())
    if BOOT in values:
        bootstrap(values[BOOT])
        asyncio.run(initialize(values))
        del values[BOOT]
        save(path, json.dumps(values))
    print(
        "Local development replica ready. Separate API and worker accounts provisioned."
    )


def local_uris(name: str) -> dict[str, str]:
    if name not in DATABASES:
        raise ValueError
    values = json.loads((PRIVATE / "local-users.json").read_text())
    return {role: uri(f"{name}_{role}", values[f"{name}_{role}"]) for role in ACCESS}


if __name__ == "__main__":
    try:
        setup()
    except Exception as exc:
        import traceback

        print(
            "Local setup stopped",
            type(exc).__name__,
            [
                (x.name, x.lineno)
                for x in traceback.extract_tb(exc.__traceback__)
                if x.filename == __file__
            ],
        )
        raise SystemExit(1) from None
