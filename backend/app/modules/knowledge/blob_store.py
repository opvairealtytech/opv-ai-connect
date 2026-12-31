from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from .limits import ResourceLimits

_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")
_BLOB_KEY_PATTERN = re.compile(
    r"^([A-Za-z0-9_-]{1,64})/([A-Za-z0-9_-]{1,64})/([A-Za-z0-9_-]{1,64})\.enc\Z"
)


class BlobStorageError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class StoredBlob:
    blob_key: str
    organization_id: str
    source_id: str
    job_id: str
    size_bytes: int
    sha256: str


class KnowledgeBlobStore(Protocol):
    async def put(
        self,
        *,
        organization_id: str,
        source_id: str,
        job_id: str,
        data: bytes,
    ) -> StoredBlob: ...

    async def get(
        self,
        *,
        organization_id: str,
        blob_key: str,
        expected_sha256: str | None = None,
    ) -> bytes: ...

    async def delete(
        self,
        *,
        organization_id: str,
        blob_key: str,
    ) -> bool: ...

    async def exists(
        self,
        *,
        organization_id: str,
        blob_key: str,
    ) -> bool: ...

    async def cleanup_orphans(
        self,
        *,
        organization_id: str,
        active_blob_keys: Iterable[str],
    ) -> int: ...


def _validate_segment(value: str, label: str) -> str:
    if _SAFE_SEGMENT.fullmatch(value) is None:
        raise BlobStorageError(f"Invalid {label}")
    return value


def _parse_blob_key(blob_key: str, *, organization_id: str) -> tuple[str, str, str]:
    match = _BLOB_KEY_PATTERN.fullmatch(blob_key)
    if match is None:
        raise BlobStorageError("Invalid blob key")
    key_org, source_id, job_id = match.groups()
    if key_org != organization_id:
        raise BlobStorageError("Cross-tenant blob access denied")
    return key_org, source_id, job_id


class LocalEncryptedBlobStore:
    """Encrypted, tenant-scoped local filesystem blob store for development."""

    def __init__(
        self,
        root_dir: str | Path,
        encryption_key: SecretStr,
        *,
        max_bytes: int = ResourceLimits.individual_file_bytes,
    ) -> None:
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        try:
            self._fernet = Fernet(encryption_key.get_secret_value().encode("ascii"))
        except (UnicodeEncodeError, ValueError):
            raise BlobStorageError("Invalid blob encryption key") from None
        self._root = Path(root_dir).resolve()
        self._max_bytes = max_bytes

    def _resolve_path(
        self, *, organization_id: str, source_id: str, job_id: str
    ) -> Path:
        org = _validate_segment(organization_id, "organization_id")
        src = _validate_segment(source_id, "source_id")
        job = _validate_segment(job_id, "job_id")
        target = (self._root / org / src / f"{job}.enc").resolve()
        if not target.is_relative_to(self._root):
            raise BlobStorageError("Path traversal rejected")
        return target

    async def put(
        self,
        *,
        organization_id: str,
        source_id: str,
        job_id: str,
        data: bytes,
    ) -> StoredBlob:
        if not data or len(data) > self._max_bytes:
            raise BlobStorageError("File size out of bounds")
        target = self._resolve_path(
            organization_id=organization_id, source_id=source_id, job_id=job_id
        )
        digest = hashlib.sha256(data).hexdigest()
        envelope = json.dumps(
            {
                "organization_id": organization_id,
                "source_id": source_id,
                "job_id": job_id,
                "sha256": digest,
                "payload_b64": base64.b64encode(data).decode("ascii"),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        ciphertext = self._fernet.encrypt(envelope)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target.with_name(f".{target.name}.{secrets.token_hex(8)}.tmp")
        try:
            with open(tmp_path, "wb") as handle:
                handle.write(ciphertext)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, target)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        return StoredBlob(
            blob_key=f"{organization_id}/{source_id}/{job_id}.enc",
            organization_id=organization_id,
            source_id=source_id,
            job_id=job_id,
            size_bytes=len(data),
            sha256=digest,
        )

    async def get(
        self,
        *,
        organization_id: str,
        blob_key: str,
        expected_sha256: str | None = None,
    ) -> bytes:
        key_org, source_id, job_id = _parse_blob_key(
            blob_key, organization_id=organization_id
        )
        target = self._resolve_path(
            organization_id=key_org, source_id=source_id, job_id=job_id
        )
        if not target.is_file():
            raise BlobStorageError("Blob not found")
        ciphertext = target.read_bytes()
        try:
            plaintext = self._fernet.decrypt(ciphertext)
            envelope = json.loads(plaintext.decode("utf-8"))
        except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError):
            raise BlobStorageError("Blob decryption or integrity failed") from None
        if (
            not isinstance(envelope, dict)
            or envelope.get("organization_id") != organization_id
            or envelope.get("source_id") != source_id
            or envelope.get("job_id") != job_id
        ):
            raise BlobStorageError("Blob binding mismatch")
        payload_b64 = envelope.get("payload_b64")
        stored_sha = envelope.get("sha256")
        if not isinstance(payload_b64, str) or not isinstance(stored_sha, str):
            raise BlobStorageError("Malformed blob envelope")
        data = base64.b64decode(payload_b64.encode("ascii"), validate=True)
        actual_sha = hashlib.sha256(data).hexdigest()
        if actual_sha != stored_sha or (
            expected_sha256 is not None and actual_sha != expected_sha256
        ):
            raise BlobStorageError("Blob checksum mismatch")
        return data

    async def delete(
        self,
        *,
        organization_id: str,
        blob_key: str,
    ) -> bool:
        key_org, source_id, job_id = _parse_blob_key(
            blob_key, organization_id=organization_id
        )
        target = self._resolve_path(
            organization_id=key_org, source_id=source_id, job_id=job_id
        )
        if not target.is_file():
            return False
        target.unlink()
        return True

    async def exists(
        self,
        *,
        organization_id: str,
        blob_key: str,
    ) -> bool:
        key_org, source_id, job_id = _parse_blob_key(
            blob_key, organization_id=organization_id
        )
        target = self._resolve_path(
            organization_id=key_org, source_id=source_id, job_id=job_id
        )
        return target.is_file()

    async def cleanup_orphans(
        self,
        *,
        organization_id: str,
        active_blob_keys: Iterable[str],
    ) -> int:
        org = _validate_segment(organization_id, "organization_id")
        org_dir = (self._root / org).resolve()
        if not org_dir.is_relative_to(self._root) or not org_dir.is_dir():
            return 0
        active = set(active_blob_keys)
        removed = 0
        for path in list(org_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self._root).as_posix()
            if path.name.endswith(".tmp") or rel not in active:
                path.unlink(missing_ok=True)
                removed += 1
        return removed
