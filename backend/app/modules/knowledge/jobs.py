from __future__ import annotations

import secrets
from datetime import timedelta
from enum import StrEnum

from pydantic import Field
from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.db.base import MongoDocument, MongoObjectId, UTCDateTime, utc_now

from .contracts import SourceType

MAX_INGESTION_ATTEMPTS = 3


class KnowledgeIngestionJobStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    OCR_REQUIRED = "ocr_required"


TERMINAL_JOB_STATUSES = frozenset(
    {
        KnowledgeIngestionJobStatus.COMPLETED,
        KnowledgeIngestionJobStatus.FAILED,
        KnowledgeIngestionJobStatus.OCR_REQUIRED,
    }
)


class KnowledgeIngestionJobDocument(MongoDocument):
    organization_id: str = Field(min_length=1, max_length=64)
    actor_user_id: MongoObjectId
    source_id: str = Field(min_length=1, max_length=64)
    source_type: SourceType
    idempotency_key: str = Field(min_length=1, max_length=128)
    status: KnowledgeIngestionJobStatus = KnowledgeIngestionJobStatus.QUEUED
    approved: bool = False
    attempts: int = Field(default=0, ge=0, le=MAX_INGESTION_ATTEMPTS)
    available_at: UTCDateTime
    lease_until: UTCDateTime | None = None
    lease_token: str | None = Field(default=None, max_length=64)
    blob_key: str | None = Field(default=None, max_length=256)
    content_sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    origin: str = Field(min_length=1, max_length=2048)
    title: str | None = Field(default=None, max_length=512)
    revision_id: MongoObjectId | None = None
    chunk_count: int = Field(default=0, ge=0)
    error_code: str | None = Field(default=None, max_length=64)
    expires_at: UTCDateTime | None = None
    created_at: UTCDateTime
    updated_at: UTCDateTime


class KnowledgeIngestionJobRepository:
    def __init__(self, database: AsyncDatabase[dict[str, object]]) -> None:
        self._collection = database["knowledge_ingestion_jobs"]

    async def enqueue(
        self,
        *,
        organization_id: str,
        actor_user_id: MongoObjectId,
        source_id: str,
        source_type: SourceType,
        idempotency_key: str,
        origin: str,
        title: str | None = None,
        blob_key: str | None = None,
        content_sha256: str | None = None,
        approved: bool = False,
        session: AsyncClientSession | None = None,
    ) -> tuple[KnowledgeIngestionJobDocument, bool]:
        """Enqueue a new job idempotently; returns (job, created)."""
        if approved:
            raise ValueError("Newly ingested knowledge cannot be auto-approved")
        existing = await self._collection.find_one(
            {
                "organization_id": organization_id,
                "idempotency_key": idempotency_key,
            },
            session=session,
        )
        if existing is not None:
            return KnowledgeIngestionJobDocument.model_validate(existing), False

        now = utc_now()
        document = KnowledgeIngestionJobDocument(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            source_id=source_id,
            source_type=source_type,
            idempotency_key=idempotency_key,
            status=KnowledgeIngestionJobStatus.QUEUED,
            approved=False,
            attempts=0,
            available_at=now,
            origin=origin,
            title=title,
            blob_key=blob_key,
            content_sha256=content_sha256,
            expires_at=None,
            created_at=now,
            updated_at=now,
        )
        try:
            await self._collection.insert_one(document.to_bson(), session=session)
            return document, True
        except DuplicateKeyError:
            replay = await self._collection.find_one(
                {
                    "organization_id": organization_id,
                    "idempotency_key": idempotency_key,
                },
                session=session,
            )
            if replay is None:
                raise
            return KnowledgeIngestionJobDocument.model_validate(replay), False

    async def get(
        self,
        *,
        organization_id: str,
        job_id: MongoObjectId,
    ) -> KnowledgeIngestionJobDocument | None:
        raw = await self._collection.find_one(
            {"_id": job_id, "organization_id": organization_id}
        )
        return (
            KnowledgeIngestionJobDocument.model_validate(raw)
            if raw is not None
            else None
        )

    async def claim_next(
        self,
        *,
        lease_seconds: int = 90,
        organization_id: str | None = None,
    ) -> KnowledgeIngestionJobDocument | None:
        now = utc_now()
        scope: dict[str, object] = {}
        if organization_id is not None:
            scope["organization_id"] = organization_id
        raw = await self._collection.find_one_and_update(
            {
                **scope,
                "attempts": {"$lt": MAX_INGESTION_ATTEMPTS},
                "$or": [
                    {
                        "status": KnowledgeIngestionJobStatus.QUEUED.value,
                        "available_at": {"$lte": now},
                    },
                    {
                        "status": KnowledgeIngestionJobStatus.PROCESSING.value,
                        "lease_until": {"$lte": now},
                    },
                ],
            },
            {
                "$set": {
                    "status": KnowledgeIngestionJobStatus.PROCESSING.value,
                    "lease_until": now + timedelta(seconds=lease_seconds),
                    "lease_token": secrets.token_urlsafe(24),
                    "updated_at": now,
                },
                "$inc": {"attempts": 1},
            },
            sort=[("available_at", 1), ("created_at", 1)],
            return_document=ReturnDocument.AFTER,
        )
        return (
            KnowledgeIngestionJobDocument.model_validate(raw)
            if raw is not None
            else None
        )

    async def renew_lease(
        self,
        job: KnowledgeIngestionJobDocument,
        *,
        lease_seconds: int = 90,
    ) -> bool:
        now = utc_now()
        result = await self._collection.update_one(
            {
                "_id": job.id,
                "organization_id": job.organization_id,
                "status": KnowledgeIngestionJobStatus.PROCESSING.value,
                "lease_token": job.lease_token,
                "lease_until": {"$gt": now},
            },
            {
                "$set": {
                    "lease_until": now + timedelta(seconds=lease_seconds),
                    "updated_at": now,
                }
            },
        )
        return result.modified_count == 1

    async def retry(
        self,
        job: KnowledgeIngestionJobDocument,
        *,
        error_code: str,
        ttl_days: int = 30,
    ) -> bool:
        now = utc_now()
        if job.attempts >= MAX_INGESTION_ATTEMPTS:
            return await self.finish(
                job,
                status=KnowledgeIngestionJobStatus.FAILED,
                error_code=error_code,
                ttl_days=ttl_days,
            )
        backoff_seconds = 30 * (2 ** max(0, job.attempts - 1))
        result = await self._collection.update_one(
            {
                "_id": job.id,
                "organization_id": job.organization_id,
                "status": KnowledgeIngestionJobStatus.PROCESSING.value,
                "lease_token": job.lease_token,
                "lease_until": {"$gt": now},
            },
            {
                "$set": {
                    "status": KnowledgeIngestionJobStatus.QUEUED.value,
                    "available_at": now + timedelta(seconds=backoff_seconds),
                    "error_code": error_code,
                    "lease_until": None,
                    "lease_token": None,
                    "expires_at": None,
                    "updated_at": now,
                }
            },
        )
        return result.modified_count == 1

    async def finish(
        self,
        job: KnowledgeIngestionJobDocument,
        *,
        status: KnowledgeIngestionJobStatus,
        revision_id: MongoObjectId | None = None,
        chunk_count: int = 0,
        error_code: str | None = None,
        ttl_days: int = 30,
        session: AsyncClientSession | None = None,
    ) -> bool:
        if status not in TERMINAL_JOB_STATUSES:
            raise ValueError("Job finish status must be terminal")
        now = utc_now()
        result = await self._collection.update_one(
            {
                "_id": job.id,
                "organization_id": job.organization_id,
                "status": KnowledgeIngestionJobStatus.PROCESSING.value,
                "lease_token": job.lease_token,
                "lease_until": {"$gt": now},
            },
            {
                "$set": {
                    "status": status.value,
                    "revision_id": revision_id,
                    "chunk_count": chunk_count,
                    "error_code": error_code,
                    "lease_until": None,
                    "lease_token": None,
                    "expires_at": now + timedelta(days=ttl_days),
                    "updated_at": now,
                }
            },
            session=session,
        )
        return result.modified_count == 1
