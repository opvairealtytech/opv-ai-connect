"""Prepare and verify the disposable, authenticated local communication pilot."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

from bson import ObjectId
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError

from app.core.config import RESEND_ADDRESS
from app.db.initialization import (
    COLLECTION_VALIDATORS,
    INDEX_DEFINITIONS,
    SCHEMA_KEY,
    SCHEMA_VERSION,
    SCHEMA_VERSION_COLLECTION,
)

BACKEND = Path(__file__).resolve().parents[1]
COMPOSE_FILE = BACKEND / "docker-compose.communication-pilot.yml"
PRIVATE_DIR = BACKEND / ".docker" / "communication-pilot"
CERT_DIR = PRIVATE_DIR / "tls"
CA_CERT = CERT_DIR / "ca.pem"
CA_KEY = CERT_DIR / "ca.key"
SERVER_CERT = CERT_DIR / "server.pem"
CREDENTIALS_FILE = PRIVATE_DIR / "credentials.json"
CONTAINER_NAME = "opv-communication-pilot-rs"
COMPOSE_PROJECT = "opv-communication-pilot"
SERVICE_NAME = "communication-pilot-rs"
DATABASE_NAME = "opv_ai_connect_dev"
HOST = "127.0.0.1"
PORT = 27018
REPLICA_SET = "rs0"
BOOTSTRAP_USER = "opv_communication_pilot_bootstrap"
API_USER = "opv_communication_pilot_api"
WORKER_USER = "opv_communication_pilot_worker"
MIGRATION_USER = "opv_communication_pilot_migration"

_API_ACTIONS: dict[str, tuple[str, ...]] = {
    "users": ("find", "insert", "update"),
    "auth_otp_active_challenges": ("find", "insert", "update"),
    "auth_otp_delivery_outbox": ("find", "insert", "update"),
    "auth_sessions": ("find", "insert", "update"),
    "auth_rate_limits": ("find", "insert", "update"),
    "auth_audit_events": ("find", "insert"),
    SCHEMA_VERSION_COLLECTION: ("find",),
}
_WORKER_ACTIONS: dict[str, tuple[str, ...]] = {
    "users": ("find", "insert"),
    "auth_otp_active_challenges": ("find", "update"),
    "auth_otp_delivery_outbox": ("find", "update"),
    "auth_rate_limits": ("find", "insert", "update"),
    "auth_audit_events": ("insert",),
}
_FORBIDDEN_ACTIONS = frozenset(
    {
        "dropCollection",
        "dropDatabase",
        "dropIndex",
        "remove",
        "bypassDocumentValidation",
        "createUser",
        "updateUser",
        "grantRole",
        "revokeRole",
    }
)


def _collection_privileges(
    actions_by_collection: dict[str, tuple[str, ...]],
) -> list[dict[str, object]]:
    return [
        {
            "resource": {"db": DATABASE_NAME, "collection": collection},
            "actions": list(actions),
        }
        for collection, actions in sorted(actions_by_collection.items())
    ]


def role_definitions() -> dict[str, dict[str, object]]:
    migration_actions: dict[str, set[str]] = {}
    for collection in COLLECTION_VALIDATORS:
        migration_actions.setdefault(collection, set()).add("collMod")
    for definition in INDEX_DEFINITIONS:
        actions = migration_actions.setdefault(definition.collection, set())
        actions.update(("createIndex", "listIndexes"))
    migration_actions.setdefault(SCHEMA_VERSION_COLLECTION, set()).add("listIndexes")
    migration_privileges = [
        {
            "resource": {"db": DATABASE_NAME, "collection": ""},
            "actions": ["createCollection", "listCollections"],
        },
        {
            "resource": {"db": DATABASE_NAME, "collection": "users"},
            "actions": ["find", "update"],
        },
        {
            "resource": {
                "db": DATABASE_NAME,
                "collection": SCHEMA_VERSION_COLLECTION,
            },
            "actions": ["find", "insert", "update"],
        },
        *_collection_privileges(
            {
                name: tuple(sorted(actions))
                for name, actions in migration_actions.items()
            }
        ),
    ]
    return {
        "opv_communication_pilot_api": {
            "privileges": _collection_privileges(_API_ACTIONS),
            "roles": [],
        },
        "opv_communication_pilot_worker": {
            "privileges": _collection_privileges(_WORKER_ACTIONS),
            "roles": [],
        },
        "opv_communication_pilot_migration": {
            "privileges": migration_privileges,
            "roles": [],
        },
    }


def _secure_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        raise RuntimeError("The communication pilot requires Windows ACLs.")
    identity = subprocess.run(
        ["whoami"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    result = subprocess.run(
        [
            "icacls",
            str(path),
            "/inheritance:r",
            "/grant:r",
            f"{identity}:(OI)(CI)F",
            "*S-1-5-18:(OI)(CI)F",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Could not restrict pilot secret directory permissions.")


def _secure_file(path: Path) -> None:
    identity = subprocess.run(
        ["whoami"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    commands = (
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"{identity}:F"],
        ["icacls", str(path), "/grant", "*S-1-5-18:F"],
    )
    for command in commands:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError("Could not restrict pilot secret file permissions.")


def _write_private(path: Path, content: bytes) -> None:
    path.write_bytes(content)
    _secure_file(path)


def _write_credentials(credentials: dict[str, str]) -> None:
    _secure_directory(PRIVATE_DIR)
    _write_private(
        CREDENTIALS_FILE,
        (json.dumps(credentials, sort_keys=True) + "\n").encode("utf-8"),
    )


def _read_credentials() -> dict[str, str]:
    _secure_directory(PRIVATE_DIR)
    try:
        content = json.loads(CREDENTIALS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise RuntimeError("Pilot credentials are unavailable or invalid.") from None
    required = {
        "api_password",
        "worker_password",
        "migration_password",
        "auth_jwt_secret",
        "auth_otp_secret",
        "auth_delivery_encryption_key",
    }
    if (
        not isinstance(content, dict)
        or not required <= content.keys()
        or any(not isinstance(content.get(name), str) for name in required)
    ):
        raise RuntimeError("Pilot credentials are unavailable or invalid.")
    return cast(dict[str, str], content)


def _new_credentials() -> dict[str, str]:
    return {
        "api_password": secrets.token_urlsafe(32),
        "worker_password": secrets.token_urlsafe(32),
        "migration_password": secrets.token_urlsafe(32),
        "auth_jwt_secret": secrets.token_urlsafe(48),
        "auth_otp_secret": secrets.token_urlsafe(48),
        "auth_delivery_encryption_key": Fernet.generate_key().decode("ascii"),
    }


def _generate_certificates(directory: Path | None = None) -> None:
    directory = directory or CERT_DIR
    ca_path = directory / "ca.pem"
    key_path = directory / "ca.key"
    server_path = directory / "server.pem"
    _secure_directory(directory)
    paths = (ca_path, key_path, server_path)
    present = tuple(path.exists() for path in paths)
    if any(present) and not all(present):
        raise RuntimeError("Pilot TLS files are incomplete; refusing to replace them.")
    if all(present):
        for path in paths:
            _secure_file(path)
        try:
            ca = x509.load_pem_x509_certificate(ca_path.read_bytes())
            server = x509.load_pem_x509_certificate(server_path.read_bytes())
            ca_private = serialization.load_pem_private_key(
                key_path.read_bytes(), password=None
            )
            server_bundle = server_path.read_bytes()
            if (
                server_bundle.count(b"-----BEGIN CERTIFICATE-----") != 1
                or server_bundle.count(b"-----BEGIN PRIVATE KEY-----") != 1
            ):
                raise ValueError("Invalid server certificate bundle.")
            server_private = serialization.load_pem_private_key(
                server_bundle[server_bundle.index(b"-----BEGIN PRIVATE KEY-----") :],
                password=None,
            )
            san = server.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value
            server.verify_directly_issued_by(ca)
        except (OSError, ValueError, InvalidSignature, x509.ExtensionNotFound):
            raise RuntimeError("Existing pilot TLS files are invalid.") from None
        if (
            ca.not_valid_after_utc <= datetime.now(UTC)
            or server.not_valid_after_utc <= datetime.now(UTC)
            or x509.IPAddress(ipaddress.ip_address(HOST)) not in san
            or x509.DNSName("localhost") not in san
            or ca_private.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            != ca.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            or server_private.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            != server.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        ):
            raise RuntimeError("Existing pilot TLS certificate is expired or invalid.")
        return

    now = datetime.now(UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    ca_name = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "OPV Communication Pilot Local CA")]
    )
    server_name = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "opv-communication-pilot.local")]
    )
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    server_cert = (
        x509.CertificateBuilder()
        .subject_name(server_name)
        .issuer_name(ca_name)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=90))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.IPAddress(ipaddress.ip_address(HOST)),
                    x509.DNSName("localhost"),
                ]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    ca_key_bytes = ca_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    server_key_bytes = server_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    _write_private(key_path, ca_key_bytes)
    _write_private(ca_path, ca_cert.public_bytes(serialization.Encoding.PEM))
    _write_private(
        server_path,
        server_cert.public_bytes(serialization.Encoding.PEM) + server_key_bytes,
    )


def _docker(*arguments: str, input_text: str | None = None) -> str:
    result = subprocess.run(
        ["docker", *arguments],
        cwd=BACKEND,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("A local Docker operation failed.")
    return result.stdout.strip()


def _container_is_ours() -> bool:
    result = subprocess.run(
        [
            "docker",
            "inspect",
            "--format",
            "{{json .Config.Labels}}",
            CONTAINER_NAME,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return False
    try:
        raw_labels: object = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("Pilot container identity could not be verified.") from None
    if not isinstance(raw_labels, dict) or not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in raw_labels.items()
    ):
        raise RuntimeError("Pilot container identity could not be verified.")
    labels = cast(dict[str, str], raw_labels)
    return (
        labels.get("com.docker.compose.project") == COMPOSE_PROJECT
        and labels.get("com.docker.compose.service") == SERVICE_NAME
    )


def _start_pilot() -> None:
    _docker(
        "compose",
        "--project-name",
        COMPOSE_PROJECT,
        "-f",
        str(COMPOSE_FILE),
        "up",
        "--pull",
        "never",
        "--detach",
        "--wait",
    )


def _ensure_port_available() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind((HOST, PORT))
        except OSError:
            raise RuntimeError("Pilot port 27018 is already in use.") from None


def _uri(username: str, password: str) -> str:
    ca_file = quote(str(CA_CERT.resolve()), safe="")
    return (
        f"mongodb://{quote(username, safe='')}:{quote(password, safe='')}"
        f"@{HOST}:{PORT}/?authSource=admin&replicaSet={REPLICA_SET}"
        f"&directConnection=true&tls=true&tlsCAFile={ca_file}"
    )


def _uri_for(role: str, credentials: dict[str, str]) -> str:
    values = {
        "api": (API_USER, credentials["api_password"]),
        "worker": (WORKER_USER, credentials["worker_password"]),
        "migration": (MIGRATION_USER, credentials["migration_password"]),
    }
    username, password = values[role]
    return _uri(username, password)


def _api_can_authenticate(credentials: dict[str, str]) -> bool:
    try:
        with MongoClient[dict[str, Any]](
            _uri_for("api", credentials),
            serverSelectionTimeoutMS=1500,
            connectTimeoutMS=1500,
        ) as client:
            client[DATABASE_NAME]["users"].find_one({"_id": ObjectId()})
        return True
    except PyMongoError:
        return False


def _role_script(credentials: dict[str, str]) -> str:
    bootstrap_password = credentials.get("bootstrap_password")
    if not bootstrap_password:
        raise RuntimeError("Pilot bootstrap credentials are unavailable.")
    users = {
        API_USER: credentials["api_password"],
        WORKER_USER: credentials["worker_password"],
        MIGRATION_USER: credentials["migration_password"],
    }
    payload = {
        "database": DATABASE_NAME,
        "bootstrap": {
            "username": BOOTSTRAP_USER,
            "password": bootstrap_password,
        },
        "users": users,
        "roles": role_definitions(),
    }
    return f"""
const config = {json.dumps(payload, separators=(",", ":"))};
const admin = db.getSiblingDB("admin");
try {{
  rs.status();
}} catch (_) {{
  try {{
    rs.initiate({{
      _id: "{REPLICA_SET}",
      members: [{{ _id: 0, host: "127.0.0.1:27017" }}]
    }});
  }} catch (_) {{}}
}}
let primary = false;
for (let attempt = 0; attempt < 60; attempt += 1) {{
  try {{
    const hello = db.adminCommand({{ hello: 1 }});
    primary = hello.setName === "{REPLICA_SET}" && hello.isWritablePrimary === true;
  }} catch (_) {{}}
  if (primary) break;
  sleep(500);
}}
if (!primary) throw new Error("Local replica set did not elect a primary");

let authenticated = false;
try {{
  authenticated = admin.auth(
    config.bootstrap.username,
    config.bootstrap.password
  ) === 1;
}} catch (_) {{}}
if (!authenticated) {{
  try {{
    admin.createUser({{
      user: config.bootstrap.username,
      pwd: config.bootstrap.password,
      roles: [{{ role: "root", db: "admin" }}]
    }});
  }} catch (_) {{
    throw new Error("Local bootstrap authorization is unavailable");
  }}
  authenticated = admin.auth(
    config.bootstrap.username,
    config.bootstrap.password
  ) === 1;
}}
if (!authenticated) throw new Error("Local bootstrap authentication failed");
const authInfo = admin.runCommand({{ connectionStatus: 1 }})
  .authInfo.authenticatedUsers;
if (!authInfo.some((user) =>
    user.user === config.bootstrap.username && user.db === "admin")) {{
  throw new Error("Local bootstrap authentication was not retained");
}}

const pilotDb = db.getSiblingDB(config.database);
for (const [name, definition] of Object.entries(config.roles)) {{
  const existing = pilotDb.getRole(name);
  if (existing) {{
    pilotDb.updateRole(name, definition);
  }} else {{
    pilotDb.createRole({{ role: name, ...definition }});
  }}
}}
for (const [username, password] of Object.entries(config.users)) {{
  const existing = admin.getUser(username);
  const user = {{
    pwd: password,
    roles: [{{ role: username, db: config.database }}]
  }};
  if (existing) admin.updateUser(username, user);
  else admin.createUser({{ user: username, ...user }});
}}
if (!admin.dropUser(config.bootstrap.username)) {{
  throw new Error("Local bootstrap identity could not be removed");
}}
print("pilot bootstrap complete");
"""


def _bootstrap_roles(credentials: dict[str, str]) -> None:
    _docker(
        "exec",
        "-i",
        CONTAINER_NAME,
        "mongosh",
        "--quiet",
        "--tls",
        "--tlsCAFile",
        "/run/communication-pilot/ca.pem",
        "--host",
        "127.0.0.1",
        "--port",
        "27017",
        input_text=_role_script(credentials),
    )


def prepare() -> None:
    if sys.platform != "win32":
        raise RuntimeError("The communication pilot is Windows-only.")
    _secure_directory(PRIVATE_DIR)
    _generate_certificates()
    if CREDENTIALS_FILE.exists():
        credentials = _read_credentials()
    else:
        credentials = _new_credentials()
        _write_credentials(credentials)

    owned_container = _container_is_ours()
    if not owned_container:
        _ensure_port_available()
    _start_pilot()

    if not _api_can_authenticate(credentials):
        if "bootstrap_password" not in credentials:
            credentials["bootstrap_password"] = secrets.token_urlsafe(32)
            _write_credentials(credentials)
        _bootstrap_roles(credentials)

    if "bootstrap_password" in credentials:
        credentials.pop("bootstrap_password")
        _write_credentials(credentials)
    if not _api_can_authenticate(credentials):
        raise RuntimeError("Pilot API database identity did not authenticate.")
    print("Dedicated TLS/authenticated rs0 prepared on 127.0.0.1:27018.")


def initialize() -> None:
    credentials = _read_credentials()
    os.environ.pop("MONGODB_URI", None)
    os.environ.pop("AUTH_WORKER_MONGODB_URI", None)
    os.environ.update(
        {
            "ENVIRONMENT": "development",
            "MONGODB_ENABLED": "true",
            "MONGODB_DATABASE": DATABASE_NAME,
            "MONGODB_MIGRATION_URI": _uri_for("migration", credentials),
        }
    )
    from scripts.initialize_database import apply_development_schema

    asyncio.run(apply_development_schema())
    print(f"Isolated communication pilot initialized at schema v{SCHEMA_VERSION}.")


def _client(role: str, credentials: dict[str, str]) -> MongoClient[dict[str, Any]]:
    return MongoClient(
        _uri_for(role, credentials),
        serverSelectionTimeoutMS=4000,
        connectTimeoutMS=4000,
        socketTimeoutMS=5000,
    )


def _assert_unauthorized(operation: object) -> None:
    try:
        cast(Any, operation)()
    except OperationFailure as exc:
        if exc.code == 13:
            return
        raise RuntimeError(
            "Pilot permission check returned an unexpected failure."
        ) from None
    raise RuntimeError("Pilot database identity has an unexpected privilege.")


def _verify_schema(database: Any) -> None:
    version = database[SCHEMA_VERSION_COLLECTION].find_one(
        {"_id": SCHEMA_KEY}, {"version": 1}
    )
    if not version or version.get("version") != SCHEMA_VERSION:
        raise RuntimeError("Pilot schema version is not the authentication baseline.")

    metadata = {item["name"]: item for item in database.list_collections()}
    for collection, validator in COLLECTION_VALIDATORS.items():
        options = metadata.get(collection, {}).get("options", {})
        if (
            options.get("validator") != validator
            or options.get("validationLevel") != "strict"
            or options.get("validationAction") != "error"
        ):
            raise RuntimeError("A pilot collection validator is missing or different.")

    for definition in INDEX_DEFINITIONS:
        indexes = database[definition.collection].index_information()
        index = indexes.get(definition.name)
        if index is None or tuple(index.get("key", ())) != definition.keys:
            raise RuntimeError(
                "A required pilot database index is missing or different."
            )
        if bool(index.get("unique", False)) != definition.unique:
            raise RuntimeError("A required pilot index uniqueness option differs.")
        if index.get("expireAfterSeconds") != definition.expire_after_seconds:
            raise RuntimeError("A required pilot TTL index option differs.")
        if index.get("partialFilterExpression") != definition.partial_filter_expression:
            raise RuntimeError("A required pilot partial-index option differs.")


def _verify_authentication(credentials: dict[str, str]) -> None:
    uri = _uri_for("api", credentials)
    ca_file = quote(str(CA_CERT.resolve()), safe="")
    anonymous_uri = (
        f"mongodb://{HOST}:{PORT}/?directConnection=true&tls=true&tlsCAFile={ca_file}"
    )
    try:
        with MongoClient[dict[str, Any]](
            anonymous_uri,
            serverSelectionTimeoutMS=1500,
            connectTimeoutMS=1500,
        ) as client:
            client[DATABASE_NAME]["users"].find_one({})
    except OperationFailure as exc:
        if exc.code != 13:
            raise RuntimeError(
                "Unauthenticated database access was not rejected."
            ) from None
    except PyMongoError:
        raise RuntimeError(
            "Unauthenticated database access was not rejected."
        ) from None
    else:
        raise RuntimeError("Unauthenticated database access was accepted.")

    wrong_uri = _uri(API_USER, secrets.token_urlsafe(32))
    try:
        with MongoClient[dict[str, Any]](
            wrong_uri,
            serverSelectionTimeoutMS=1500,
            connectTimeoutMS=1500,
        ) as client:
            client[DATABASE_NAME]["users"].find_one({"_id": ObjectId()})
    except OperationFailure as exc:
        if exc.code != 18:
            raise RuntimeError(
                "Invalid database credentials were not rejected."
            ) from None
    except PyMongoError:
        raise RuntimeError("Invalid database credentials were not rejected.") from None
    else:
        raise RuntimeError("Invalid database credentials were accepted.")

    try:
        with MongoClient[dict[str, Any]](
            "mongodb://127.0.0.1:27018/?directConnection=true&tls=false",
            serverSelectionTimeoutMS=1500,
            connectTimeoutMS=1500,
        ) as client:
            client.admin.command("ping")
    except PyMongoError:
        pass
    else:
        raise RuntimeError("MongoDB accepted a non-TLS connection.")

    with MongoClient[dict[str, Any]](uri, serverSelectionTimeoutMS=4000) as client:
        hello = client.admin.command("hello")
        if (
            hello.get("setName") != REPLICA_SET
            or hello.get("isWritablePrimary") is not True
        ):
            raise RuntimeError("Pilot replica-set topology is not ready.")


def _verify_transaction(api_database: Any) -> None:
    now = datetime.now(UTC)
    identifier_hash = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
    probe_id = ObjectId()
    probe = {
        "_id": probe_id,
        "scope": "communication_pilot_transaction_probe",
        "identifier_hash": identifier_hash,
        "window_started_at": now,
        "expires_at": now + timedelta(seconds=60),
        "count": 1,
        "created_at": now,
        "updated_at": now,
    }
    client = api_database.client
    with client.start_session() as session:
        with session.start_transaction():
            api_database["auth_rate_limits"].insert_one(probe, session=session)
            api_database["auth_rate_limits"].update_one(
                {"_id": probe_id},
                {"$inc": {"count": 1}, "$set": {"updated_at": now}},
                session=session,
            )
    stored = api_database["auth_rate_limits"].find_one({"_id": probe_id})
    if stored is None or stored.get("count") != 2:
        raise RuntimeError("Replica-set transaction did not commit correctly.")


def _check_api_readiness(credentials: dict[str, str]) -> None:
    port_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        port_socket.bind((HOST, 0))
        port = port_socket.getsockname()[1]
    finally:
        port_socket.close()
    environment = _runtime_environment("api", credentials, email_provider="mock")
    environment.update({"HOST": HOST, "PORT": str(port)})
    process = subprocess.Popen(
        [sys.executable, "-m", "app.main"],
        cwd=BACKEND,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        base = f"http://{HOST}:{port}/api/v1/health"
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("Pilot API exited before readiness.")
            try:
                with urlopen(base + "/database", timeout=1) as response:
                    body = json.loads(response.read())
                    if response.status == 200 and body == {"status": "connected"}:
                        with urlopen(base + "/live", timeout=1) as live:
                            if live.status == 200:
                                return
            except (OSError, URLError, TimeoutError, json.JSONDecodeError):
                time.sleep(0.25)
        raise RuntimeError("Pilot API readiness check timed out.")
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _runtime_environment(
    role: str,
    credentials: dict[str, str],
    *,
    email_provider: str,
    sms_provider: str = "disabled",
) -> dict[str, str]:
    environment = os.environ.copy()
    environment.update(
        {
            "ENVIRONMENT": "development",
            "DEBUG": "false",
            "MONGODB_ENABLED": "true",
            "MONGODB_DATABASE": DATABASE_NAME,
            "AUTH_ENABLED": "true",
            "AUTH_JWT_SECRET": credentials["auth_jwt_secret"],
            "AUTH_OTP_SECRET": credentials["auth_otp_secret"],
            "AUTH_DELIVERY_ENCRYPTION_KEY": credentials["auth_delivery_encryption_key"],
            "AUTH_EMAIL_PROVIDER": email_provider,
            "AUTH_EMAIL_FROM": RESEND_ADDRESS,
            "AUTH_SMS_PROVIDER": sms_provider,
            "AUTH_OTP_TTL_SECONDS": "120",
            "HOST": HOST,
            "PORT": "8000",
            "LOG_LEVEL": "INFO",
        }
    )
    for name in (
        "RESEND_API_KEY",
        "RESEND_ALLOWED_RECIPIENTS",
        "TWOFACTOR_TEST_KEY",
        "TWOFACTOR_TEMPLATE_NAME",
        "TWOFACTOR_API_KEY",
        "TWOFACTOR_ALLOWED_NUMBERS",
        "TWOFACTOR_LIVE_ENABLED",
        "TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED",
        "TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED",
        "AUTH_SMS_URL",
        "AUTH_SMS_TOKEN",
        "AUTH_SMS_SENDER",
    ):
        environment.pop(name, None)
    if role == "api":
        environment["MONGODB_URI"] = _uri_for("api", credentials)
        environment.pop("AUTH_WORKER_MONGODB_URI", None)
        environment.pop("RESEND_API_KEY", None)
        environment.pop("RESEND_ALLOWED_RECIPIENTS", None)
    else:
        environment["AUTH_WORKER_MONGODB_URI"] = _uri_for("worker", credentials)
        environment.pop("MONGODB_URI", None)
    if sms_provider in ("2factor_live", "2factor_custom_live"):
        environment["AUTH_SMS_ALLOWED_COUNTRIES"] = '["IN"]'
        environment["AUTH_SMS_CIRCUIT_BREAKER_ENABLED"] = "true"
    return environment


def _check_worker_readiness(credentials: dict[str, str]) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.auth_delivery_worker",
            "--check",
        ],
        cwd=BACKEND,
        env=_runtime_environment("worker", credentials, email_provider="mock"),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Pilot authentication worker readiness check failed.")


def verify() -> None:
    credentials = _read_credentials()
    _verify_authentication(credentials)
    with _client("migration", credentials) as migration_client:
        migration_database = migration_client[DATABASE_NAME]
        _verify_schema(migration_database)
        _assert_unauthorized(
            lambda: migration_database["users"].delete_one(
                {"_id": ObjectId("000000000000000000000000")}
            )
        )
    with _client("api", credentials) as api_client:
        api_database = api_client[DATABASE_NAME]
        _verify_transaction(api_database)
        _assert_unauthorized(
            lambda: api_database[SCHEMA_VERSION_COLLECTION].update_one(
                {"_id": "__communication_pilot_permission_probe__"},
                {"$set": {"version": SCHEMA_VERSION + 1}},
            )
        )
    with _client("worker", credentials) as worker_client:
        worker_database = worker_client[DATABASE_NAME]
        worker_database["auth_otp_delivery_outbox"].find_one(
            {"challenge_id": "__communication_pilot_permission_probe__"}
        )
        _assert_unauthorized(
            lambda: worker_database["users"].update_one(
                {"_id": ObjectId("000000000000000000000000")},
                {"$set": {"status": "active"}},
            )
        )
    _check_api_readiness(credentials)
    _check_worker_readiness(credentials)
    print(
        "Pilot verified: TLS, authentication, rs0 transaction, V6 validators/indexes, "
        "least-privilege denials, API readiness, worker readiness."
    )


def run_api(
    use_resend: bool,
    queue_twofactor_sms: bool = False,
    queue_twofactor_custom_sms: bool = False,
) -> None:
    if queue_twofactor_sms and queue_twofactor_custom_sms:
        raise RuntimeError("Select exactly one 2Factor SMS transport.")
    credentials = _read_credentials()
    environment = _runtime_environment(
        "api",
        credentials,
        email_provider="resend" if use_resend else "mock",
        sms_provider=(
            "2factor_custom_live"
            if queue_twofactor_custom_sms
            else "2factor_live"
            if queue_twofactor_sms
            else "disabled"
        ),
    )
    raise SystemExit(
        subprocess.run(
            [sys.executable, "-m", "app.main"],
            cwd=BACKEND,
            env=environment,
            check=False,
        ).returncode
    )


def run_resend_once() -> None:
    credentials = _read_credentials()
    key = os.environ.get("RESEND_API_KEY")
    allowlist_value = os.environ.get("RESEND_ALLOWED_RECIPIENTS")
    if not key or not allowlist_value:
        raise RuntimeError(
            "Inject the approved worker-only Resend key and one-address allowlist."
        )
    try:
        allowlist = json.loads(allowlist_value)
    except json.JSONDecodeError:
        raise RuntimeError("The worker recipient allowlist is invalid.") from None
    if (
        not isinstance(allowlist, list)
        or len(allowlist) != 1
        or not isinstance(allowlist[0], str)
        or allowlist[0] != allowlist[0].casefold()
        or "*" in allowlist[0]
    ):
        raise RuntimeError("The pilot requires one exact lowercase recipient.")
    environment = _runtime_environment("worker", credentials, email_provider="resend")
    environment["RESEND_API_KEY"] = os.environ["RESEND_API_KEY"]
    environment["RESEND_ALLOWED_RECIPIENTS"] = os.environ["RESEND_ALLOWED_RECIPIENTS"]
    raise SystemExit(
        subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.auth_delivery_worker",
                "--resend-once",
            ],
            cwd=BACKEND,
            env=environment,
            check=False,
        ).returncode
    )


def run_twofactor_once(*, custom_otp: bool = False) -> None:
    credentials = _read_credentials()
    key = os.environ.get("TWOFACTOR_API_KEY")
    allowlist_value = os.environ.get("TWOFACTOR_ALLOWED_NUMBERS")
    template = os.environ.get("TWOFACTOR_TEMPLATE_NAME")
    if not key or not allowlist_value or not template:
        raise RuntimeError(
            "Inject the worker-only 2Factor key, one-number allowlist and template."
        )
    if (
        os.environ.get("TWOFACTOR_LIVE_ENABLED") != "true"
        or os.environ.get("TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED") != "true"
        or os.environ.get("TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED") != "true"
    ):
        raise RuntimeError(
            "Live SMS requires explicit account, template and live-send confirmations."
        )
    try:
        allowlist = json.loads(allowlist_value)
    except json.JSONDecodeError:
        raise RuntimeError("The worker mobile allowlist is invalid.") from None
    if (
        not isinstance(allowlist, list)
        or len(allowlist) != 1
        or not isinstance(allowlist[0], str)
        or re.fullmatch(r"\+91[6-9][0-9]{9}", allowlist[0]) is None
        or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", template) is None
        or template.upper() == "AUTOGEN"
    ):
        raise RuntimeError(
            "The pilot requires one canonical Indian mobile and explicit template."
        )
    provider = "2factor_custom_live" if custom_otp else "2factor_live"
    environment = _runtime_environment(
        "worker", credentials, email_provider="disabled", sms_provider=provider
    )
    environment["TWOFACTOR_API_KEY"] = key
    environment["TWOFACTOR_ALLOWED_NUMBERS"] = allowlist_value
    environment["TWOFACTOR_TEMPLATE_NAME"] = template
    environment["TWOFACTOR_LIVE_ENABLED"] = "true"
    environment["TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED"] = "true"
    environment["TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED"] = "true"
    try:
        return_code = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.auth_delivery_worker",
                "--twofactor-once",
            ],
            cwd=BACKEND,
            env=environment,
            check=False,
        ).returncode
    finally:
        os.environ.pop("TWOFACTOR_API_KEY", None)
    raise SystemExit(return_code)


def stop() -> None:
    if not _container_is_ours():
        raise RuntimeError("Refusing to stop a container not owned by this pilot.")
    _docker(
        "compose",
        "--project-name",
        COMPOSE_PROJECT,
        "-f",
        str(COMPOSE_FILE),
        "down",
    )
    print("Pilot container stopped; tmpfs database contents were discarded.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "prepare", help="Create certificates, roles, and the local rs0."
    )
    commands.add_parser("initialize", help="Apply the guarded V6 base schema.")
    commands.add_parser("verify", help="Verify TLS, roles, schema, API and worker.")
    api_parser = commands.add_parser(
        "run-api", help="Run the local API without provider credentials."
    )
    api_parser.add_argument("--resend", action="store_true")
    twofactor_modes = api_parser.add_mutually_exclusive_group()
    twofactor_modes.add_argument("--twofactor-sms-queue", action="store_true")
    twofactor_modes.add_argument("--twofactor-custom-sms-queue", action="store_true")
    commands.add_parser(
        "run-resend-once",
        help=(
            "Run only the existing worker one-shot flow with its env-injected secrets."
        ),
    )
    commands.add_parser(
        "run-twofactor-once",
        help="Run one header-based 2Factor SMS attempt for a selected challenge.",
    )
    commands.add_parser(
        "run-twofactor-custom-once",
        help="Run one Custom OTP URL SMS attempt for a selected challenge.",
    )
    commands.add_parser("stop", help="Stop only this pilot and discard tmpfs data.")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare()
        elif args.command == "initialize":
            initialize()
        elif args.command == "verify":
            verify()
        elif args.command == "run-api":
            run_api(
                args.resend,
                args.twofactor_sms_queue,
                args.twofactor_custom_sms_queue,
            )
        elif args.command == "run-resend-once":
            run_resend_once()
        elif args.command == "run-twofactor-once":
            run_twofactor_once()
        elif args.command == "run-twofactor-custom-once":
            run_twofactor_once(custom_otp=True)
        else:
            stop()
    except (OSError, PyMongoError, RuntimeError, subprocess.SubprocessError) as exc:
        print(
            f"Communication pilot stopped safely ({type(exc).__name__}).",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
