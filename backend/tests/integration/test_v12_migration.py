"""V12 additive knowledge infrastructure migration and replica-set job tests."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from bson import ObjectId
from pymongo.errors import OperationFailure

from app.core.v8_target import V12_MIGRATION_USER, approved_atlas_uri_for_user
from app.db.base import utc_now
from app.db.migration_v8 import MigrationConflict
from app.db.migration_v9 import SCHEMA_KEY, SCHEMA_VERSION_COLLECTION, migrate_v9
from app.db.migration_v10 import migrate_v10
from app.db.migration_v11 import migrate_v11
from app.db.migration_v12 import (
    V12_JOBS_COLLECTION,
    PlanV12,
    inspect_v12,
    migrate_v12,
)
from app.modules.knowledge.contracts import SourceType
from app.modules.knowledge.jobs import (
    KnowledgeIngestionJobRepository,
    KnowledgeIngestionJobStatus,
)
from scripts.migrate_v12 import main as migrate_v12_cli
from scripts.rehearse_migration_v12 import main as rehearse_v12_cli
from tests.integration import test_h2_agents_http as h2
from tests.integration import test_local_replica_set as local

pytestmark = h2.pytestmark
rs_db = local.rs_db
api = h2.api


async def _prepare_v11_db_with_legacy_roles(api_fixture: Any) -> tuple[Any, ObjectId]:
    client, _root, db, org_id = api_fixture
    await migrate_v9(db, confirm_target=db.name)
    await migrate_v10(db, confirm_target=db.name)
    await migrate_v11(db, confirm_target=db.name)

    # Simulate a pre-V12 DB where system roles do not yet have knowledge.* permissions
    # and the roles validator does not yet include knowledge.*.
    await db["roles"].update_many(
        {"is_system_role": True},
        {"$pull": {"permissions": {"$in": ["knowledge.read", "knowledge.manage"]}}},
    )
    now = utc_now()
    await db["roles"].insert_one(
        {
            "_id": ObjectId(),
            "organization_id": org_id,
            "name": "Custom Support",
            "normalized_name": "custom support",
            "description": "Custom role must not be silently expanded",
            "permissions": ["organization.read"],
            "is_system_role": False,
            "created_at": now,
            "updated_at": now,
        }
    )
    return db, org_id


async def test_v12_migrates_v11_preserving_data_and_custom_roles(api: Any) -> None:
    db, org_id = await _prepare_v11_db_with_legacy_roles(api)

    pre_plan = await inspect_v12(db)
    assert pre_plan.version == 11
    assert pre_plan.create_collections == (V12_JOBS_COLLECTION,)
    assert set(pre_plan.missing_indexes) == {
        "knowledge_ingestion_jobs_org_status_avail",
        "knowledge_ingestion_jobs_org_idempotency_uq",
        "knowledge_ingestion_jobs_expires_ttl",
    }
    assert set(pre_plan.backfill_system_roles) == {
        "owner",
        "administrator",
        "manager",
        "agent",
        "viewer",
    }

    await migrate_v12(db, confirm_target=db.name)

    marker = await db[SCHEMA_VERSION_COLLECTION].find_one({"_id": SCHEMA_KEY})
    assert marker is not None and marker["version"] == 12
    assert "v12_migration" not in marker

    # System roles backfilled; custom role untouched.
    owner = await db["roles"].find_one(
        {"organization_id": org_id, "normalized_name": "owner"}
    )
    viewer = await db["roles"].find_one(
        {"organization_id": org_id, "normalized_name": "viewer"}
    )
    custom = await db["roles"].find_one(
        {"organization_id": org_id, "normalized_name": "custom support"}
    )
    assert owner is not None and {
        "knowledge.read",
        "knowledge.manage",
    } <= set(owner["permissions"])
    assert viewer is not None and "knowledge.read" in viewer["permissions"]
    assert "knowledge.manage" not in viewer["permissions"]
    assert custom is not None and custom["permissions"] == ["organization.read"]

    # Strict validator rejects extra fields on knowledge_ingestion_jobs.
    now = utc_now()
    with pytest.raises(OperationFailure):
        await db[V12_JOBS_COLLECTION].insert_one(
            {
                "_id": ObjectId(),
                "organization_id": str(org_id),
                "actor_user_id": ObjectId(),
                "source_id": "s1",
                "source_type": "pdf",
                "idempotency_key": "k1",
                "status": "queued",
                "approved": False,
                "attempts": 0,
                "available_at": now,
                "origin": "upload://a.pdf",
                "chunk_count": 0,
                "unexpected": True,
                "created_at": now,
                "updated_at": now,
            }
        )

    # Idempotent repeated migration.
    await migrate_v12(db, confirm_target=db.name)
    assert await inspect_v12(db) == PlanV12(12, (), (), False, ())


async def test_v12_resumes_partial_failure_and_rejects_unauthorized(api: Any) -> None:
    db, _org_id = await _prepare_v11_db_with_legacy_roles(api)

    await db[SCHEMA_VERSION_COLLECTION].update_one(
        {"_id": SCHEMA_KEY, "version": 11},
        {"$set": {"v12_migration": "in_progress"}},
    )
    await db.create_collection(V12_JOBS_COLLECTION)
    # Test partial failure: marker in_progress, collection missing.
    await db[V12_JOBS_COLLECTION].drop()

    await migrate_v12(db, confirm_target=db.name)
    assert await inspect_v12(db) == PlanV12(12, (), (), False, ())

    with pytest.raises(MigrationConflict):
        await migrate_v12(db, confirm_target="wrong_db")

    with pytest.raises(SystemExit):
        approved_atlas_uri_for_user(
            "mongodb+srv://opv_migration_v11_dev:secret@opv-connect-dev.50wow18.mongodb.net/opv_ai_connect_dev",
            V12_MIGRATION_USER,
        )

    with pytest.raises(SystemExit):
        migrate_v12_cli(["--apply", "--confirm-target", "opv_ai_connect_dev"])

    with pytest.raises(SystemExit):
        rehearse_v12_cli(
            [
                "--apply",
                "--database",
                "opv_ai_connect_dev",
                "--confirm-target",
                "opv_ai_connect_dev",
            ]
        )


async def test_v12_ingestion_job_lifecycle_leases_and_tenant_isolation(
    api: Any,
) -> None:
    db, org_id = await _prepare_v11_db_with_legacy_roles(api)
    await migrate_v12(db, confirm_target=db.name)

    repo = KnowledgeIngestionJobRepository(db)
    actor = ObjectId()
    org_a = str(org_id)
    org_b = str(ObjectId())

    job, created = await repo.enqueue(
        organization_id=org_a,
        actor_user_id=actor,
        source_id="src_pdf",
        source_type=SourceType.PDF,
        idempotency_key="idem-pdf-1",
        origin="upload://manual.pdf",
        blob_key=f"{org_a}/src_pdf/job1.enc",
        content_sha256="a" * 64,
    )
    assert created is True
    assert job.approved is False
    assert job.expires_at is None

    # Idempotent replay returns existing job without creating a duplicate.
    replay, created2 = await repo.enqueue(
        organization_id=org_a,
        actor_user_id=actor,
        source_id="src_pdf",
        source_type=SourceType.PDF,
        idempotency_key="idem-pdf-1",
        origin="upload://manual.pdf",
    )
    assert created2 is False
    assert replay.id == job.id

    # Tenant isolation on get.
    assert await repo.get(organization_id=org_b, job_id=job.id) is None
    assert await repo.get(organization_id=org_a, job_id=job.id) is not None

    # Atomic claim + lease fencing.
    claimed = await repo.claim_next(lease_seconds=60, organization_id=org_a)
    assert claimed is not None and claimed.attempts == 1
    assert claimed.status is KnowledgeIngestionJobStatus.PROCESSING
    assert await repo.claim_next(lease_seconds=60, organization_id=org_a) is None

    # Simulate expired lease recovery.
    await db[V12_JOBS_COLLECTION].update_one(
        {"_id": claimed.id},
        {"$set": {"lease_until": utc_now() - timedelta(seconds=5)}},
    )
    reclaimed = await repo.claim_next(lease_seconds=60, organization_id=org_a)
    assert reclaimed is not None and reclaimed.attempts == 2
    assert reclaimed.lease_token != claimed.lease_token

    # Stale lease token cannot finish job.
    assert (
        await repo.finish(
            claimed,
            status=KnowledgeIngestionJobStatus.COMPLETED,
            revision_id=ObjectId(),
            chunk_count=3,
        )
        is False
    )

    # Current lease finishes job and sets terminal TTL expires_at.
    rev_id = ObjectId()
    assert (
        await repo.finish(
            reclaimed,
            status=KnowledgeIngestionJobStatus.COMPLETED,
            revision_id=rev_id,
            chunk_count=3,
        )
        is True
    )
    finished = await repo.get(organization_id=org_a, job_id=job.id)
    assert finished is not None
    assert finished.status is KnowledgeIngestionJobStatus.COMPLETED
    assert finished.expires_at is not None
    assert finished.approved is False
