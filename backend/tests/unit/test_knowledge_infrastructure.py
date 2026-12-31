from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.modules.knowledge.blob_store import BlobStorageError, LocalEncryptedBlobStore
from app.modules.knowledge.contracts import SourceType
from app.modules.knowledge.jobs import (
    KnowledgeIngestionJobDocument,
    KnowledgeIngestionJobStatus,
)
from app.modules.roles.models import RoleName
from app.modules.roles.templates import DEFAULT_ROLE_TEMPLATES


def test_knowledge_blob_encryption_key_config_validation() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, knowledge_blob_encryption_key=SecretStr("not-fernet"))
    key = Fernet.generate_key().decode("ascii")
    s = Settings(_env_file=None, knowledge_blob_encryption_key=SecretStr(key))
    assert s.knowledge_blob_encryption_key is not None
    assert s.knowledge_blob_storage_dir == ".knowledge-blobs"


@pytest.mark.asyncio
async def test_local_encrypted_blob_store_round_trip_and_isolation(
    tmp_path: Path,
) -> None:
    key = SecretStr(Fernet.generate_key().decode("ascii"))
    store = LocalEncryptedBlobStore(tmp_path, key, max_bytes=1024)

    stored = await store.put(
        organization_id="org_a",
        source_id="src_1",
        job_id="job_1",
        data=b"hello knowledge",
    )
    assert await store.exists(organization_id="org_a", blob_key=stored.blob_key)
    raw_on_disk = (tmp_path / "org_a" / "src_1" / "job_1.enc").read_bytes()
    assert b"hello knowledge" not in raw_on_disk

    got = await store.get(
        organization_id="org_a",
        blob_key=stored.blob_key,
        expected_sha256=stored.sha256,
    )
    assert got == b"hello knowledge"

    # Cross-tenant access denied
    with pytest.raises(BlobStorageError, match="Cross-tenant"):
        await store.get(organization_id="org_b", blob_key=stored.blob_key)

    # Path traversal rejected
    with pytest.raises(BlobStorageError):
        await store.put(
            organization_id="../escape",
            source_id="src_1",
            job_id="job_1",
            data=b"bad",
        )

    # Oversized file rejected
    with pytest.raises(BlobStorageError, match="size"):
        await store.put(
            organization_id="org_a",
            source_id="src_1",
            job_id="job_big",
            data=b"x" * 2048,
        )

    # Tampering detected
    enc_file = tmp_path / "org_a" / "src_1" / "job_1.enc"
    enc_file.write_bytes(raw_on_disk + b"tamper")
    with pytest.raises(BlobStorageError):
        await store.get(organization_id="org_a", blob_key=stored.blob_key)


@pytest.mark.asyncio
async def test_local_encrypted_blob_store_orphan_cleanup(tmp_path: Path) -> None:
    key = SecretStr(Fernet.generate_key().decode("ascii"))
    store = LocalEncryptedBlobStore(tmp_path, key)

    keep = await store.put(
        organization_id="org_a", source_id="s1", job_id="j_keep", data=b"keep"
    )
    orphan = await store.put(
        organization_id="org_a", source_id="s1", job_id="j_orphan", data=b"orphan"
    )
    other_org = await store.put(
        organization_id="org_b", source_id="s1", job_id="j_other", data=b"other"
    )

    removed = await store.cleanup_orphans(
        organization_id="org_a", active_blob_keys=[keep.blob_key]
    )
    assert removed == 1
    assert await store.exists(organization_id="org_a", blob_key=keep.blob_key)
    assert not await store.exists(organization_id="org_a", blob_key=orphan.blob_key)
    assert await store.exists(organization_id="org_b", blob_key=other_org.blob_key)


def test_knowledge_rbac_default_templates_and_job_defaults() -> None:
    by_name = {t.name: t for t in DEFAULT_ROLE_TEMPLATES}
    assert "knowledge.read" in by_name[RoleName.OWNER].permissions
    assert "knowledge.manage" in by_name[RoleName.OWNER].permissions
    assert "knowledge.manage" in by_name[RoleName.MANAGER].permissions
    assert "knowledge.read" in by_name[RoleName.VIEWER].permissions
    assert "knowledge.manage" not in by_name[RoleName.VIEWER].permissions
    assert "knowledge.manage" not in by_name[RoleName.AGENT].permissions

    from datetime import UTC, datetime

    from bson import ObjectId

    now = datetime.now(tz=UTC)
    doc = KnowledgeIngestionJobDocument(
        organization_id=str(ObjectId()),
        actor_user_id=ObjectId(),
        source_id="src_1",
        source_type=SourceType.PDF,
        idempotency_key="idem-1",
        available_at=now,
        origin="upload://doc.pdf",
        created_at=now,
        updated_at=now,
    )
    assert doc.approved is False
    assert doc.status is KnowledgeIngestionJobStatus.QUEUED
    assert doc.expires_at is None
