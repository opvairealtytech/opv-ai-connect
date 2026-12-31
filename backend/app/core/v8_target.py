"""Offline validation of the independently approved Atlas migration target."""

import re
from urllib.parse import urlsplit

from app.core.config import MigrationSettings

DEVELOPMENT = "opv_ai_connect_dev"
LOCAL_URI = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"
ATLAS_HOST = "opv-connect-dev.50wow18.mongodb.net"
MIGRATION_USER = "opv_migration_v8_dev"
V9_MIGRATION_USER = "opv_migration_v9_dev"
V10_MIGRATION_USER = "opv_migration_v10_dev"
V11_MIGRATION_USER = "opv_migration_v11_dev"
V12_MIGRATION_USER = "opv_migration_v12_dev"


def approved_atlas_uri_for_user(uri: str, migration_user: str) -> str:
    parts = urlsplit(uri)
    if (
        parts.scheme != "mongodb+srv"
        or parts.username != migration_user
        or not parts.password
        or parts.netloc != f"{migration_user}:{parts.password}@{ATLAS_HOST}"
        or not re.fullmatch(r"(?:[a-zA-Z0-9._~-]|%[a-fA-F0-9]{2})+", parts.password)
        or parts.path not in ("", "/", f"/{DEVELOPMENT}")
        or parts.fragment
        or parts.query not in ("", "retryWrites=true&w=majority")
        or "#" in uri
    ):
        raise SystemExit("Unapproved Atlas cluster, identity, database or URI options.")
    return uri


def validate_restore(name: str) -> None:
    if not re.fullmatch(r"opv_v8_restore_[0-9a-f]{32}", name):
        raise SystemExit(
            "Use a unique opv_v8_restore_ name with 32 lowercase hex digits."
        )


def approved_atlas_uri(settings: MigrationSettings) -> str:
    if (
        not {"environment", "mongodb_database"} <= settings.model_fields_set
        or settings.environment != "development"
        or not settings.mongodb_enabled
        or settings.mongodb_database != DEVELOPMENT
        or not settings.mongodb_uri
    ):
        raise SystemExit(
            "Expected enabled development migration settings for opv_ai_connect_dev."
        )
    uri = settings.mongodb_uri.get_secret_value()
    parts = urlsplit(uri)
    # Reject alternate authority, auth database and transport overrides before DNS.
    if (
        parts.scheme != "mongodb+srv"
        or parts.username != MIGRATION_USER
        or not parts.password
        or parts.netloc != f"{MIGRATION_USER}:{parts.password}@{ATLAS_HOST}"
        or not re.fullmatch(r"(?:[a-zA-Z0-9._~-]|%[a-fA-F0-9]{2})+", parts.password)
        or parts.path not in ("", "/", f"/{DEVELOPMENT}")
        or parts.fragment
        or parts.query not in ("", "retryWrites=true&w=majority")
        or "#" in uri
    ):
        raise SystemExit("Unapproved Atlas cluster, identity, database or URI options.")
    return uri
