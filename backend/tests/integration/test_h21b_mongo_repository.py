from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from app.db.migration_v9 import migrate_v9
from app.db.migration_v10 import migrate_v10
from app.modules.knowledge.chunking import chunk_document
from app.modules.knowledge.models import DocumentRevision
from app.modules.knowledge.mongo_repository import MongoKnowledgeRepository
from tests.integration import test_local_replica_set as local

rs_db = local.rs_db
pytestmark = local.pytestmark


@pytest.mark.asyncio
async def test_mongo_repository_persists_transactionally_and_is_tenant_scoped(
    rs_db: Any,
) -> None:
    await migrate_v9(rs_db, confirm_target=rs_db.name)
    await migrate_v10(rs_db, confirm_target=rs_db.name)
    repository = MongoKnowledgeRepository(rs_db)
    revision = DocumentRevision(
        id="0123456789abcdef01234567",
        organization_id="org-a",
        source_id="faq",
        revision=1,
        content_hash="a" * 64,
        status="ingested",
        text="Synthetic Bengaluru business FAQ.",
        origin="fixture://faq.txt",
        title="FAQ",
        extracted_at=datetime.now(UTC),
    )
    chunks = chunk_document(
        organization_id="org-a",
        source_id="faq",
        revision_id=revision.id,
        text=revision.text,
        origin=revision.origin,
        title=revision.title,
    )
    first = await repository.ingest(revision, chunks)
    assert first[1] is False
    persisted = await repository.approved_chunks("org-a", ["faq"])
    assert len(persisted) == 1
    assert persisted[0].organization_id == "org-a"
    assert await repository.approved_chunks("org-b", ["faq"]) == ()


@pytest.mark.asyncio
async def test_mongo_duplicate_and_failed_transaction_roll_back(rs_db: Any) -> None:
    await migrate_v9(rs_db, confirm_target=rs_db.name)
    await migrate_v10(rs_db, confirm_target=rs_db.name)
    repository = MongoKnowledgeRepository(rs_db)
    revision = DocumentRevision(
        id="1123456789abcdef01234567",
        organization_id="org-a",
        source_id="duplicate",
        revision=1,
        content_hash="b" * 64,
        status="ingested",
        text="Duplicate source.",
        origin="fixture://duplicate.txt",
        extracted_at=datetime.now(UTC),
    )
    chunks = chunk_document(
        organization_id="org-a",
        source_id="duplicate",
        revision_id=revision.id,
        text=revision.text,
        origin=revision.origin,
        title=None,
    )
    assert (await repository.ingest(revision, chunks))[1] is False
    assert (await repository.ingest(revision, chunks))[1] is True

    bad = revision.model_copy(
        update={
            "id": "2123456789abcdef01234567",
            "source_id": "rollback",
            "content_hash": "c" * 64,
        }
    )
    bad_chunks = [
        chunk.model_copy(update={"source_id": "wrong", "revision_id": bad.id})
        for chunk in chunks
    ]
    try:
        await repository.ingest(bad, bad_chunks)
    except ValueError:
        pass
    else:
        raise AssertionError("chunk boundary mismatch accepted")
    assert (
        await rs_db["knowledge_revisions"].find_one({"source_id": "rollback"}) is None
    )


@pytest.mark.asyncio
async def test_mongo_concurrent_duplicate_and_restart_persistence(rs_db: Any) -> None:
    await migrate_v9(rs_db, confirm_target=rs_db.name)
    await migrate_v10(rs_db, confirm_target=rs_db.name)
    revision = DocumentRevision(
        id="3123456789abcdef01234567",
        organization_id="org-a",
        source_id="concurrent",
        revision=1,
        content_hash="d" * 64,
        status="ingested",
        text="Concurrent persistence fixture.",
        origin="fixture://concurrent.txt",
        extracted_at=datetime.now(UTC),
    )
    chunks = chunk_document(
        organization_id="org-a",
        source_id="concurrent",
        revision_id=revision.id,
        text=revision.text,
        origin=revision.origin,
        title=None,
    )
    repository = MongoKnowledgeRepository(rs_db)
    outcomes = await asyncio.gather(
        repository.ingest(revision, chunks),
        repository.ingest(revision, chunks),
    )
    assert sorted(duplicate for _revision, duplicate in outcomes) == [False, True]
    restarted = MongoKnowledgeRepository(rs_db)
    assert len(await restarted.approved_chunks("org-a", ["concurrent"])) == 1
