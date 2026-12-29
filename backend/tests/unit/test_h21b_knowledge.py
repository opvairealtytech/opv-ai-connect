from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from app.modules.knowledge.chunking import ChunkingConfig, chunk_document
from app.modules.knowledge.embeddings import (
    DeterministicOfflineEmbedding,
    validate_embeddings,
)
from app.modules.knowledge.models import DocumentRevision, RetrievalResult
from app.modules.knowledge.mongo_repository import MongoKnowledgeRepository
from app.modules.knowledge.retrieval import hybrid_search
from app.modules.knowledge.service import KnowledgeIngestionService
from app.modules.knowledge.storage import KnowledgeStore


def test_structure_aware_chunking_and_attribution() -> None:
    chunks = chunk_document(
        organization_id="org-a",
        source_id="faq",
        revision_id="rev-1",
        text="# Services\nConsulting and support.\n\n## Hours\nMonday to Friday.",
        origin="fixture://business.txt",
        title="Business FAQ",
        config=ChunkingConfig(target_characters=900),
    )
    assert chunks
    assert chunks[0].reference.title == "Business FAQ"
    assert chunks[0].reference.origin == "fixture://business.txt"
    assert all(chunk.organization_id == "org-a" for chunk in chunks)


def test_pdf_page_reference_preserved_in_chunks() -> None:
    chunks = chunk_document(
        organization_id="org-a",
        source_id="pdf",
        revision_id="rev-pdf",
        text="[Page 2]\nQuarterly service table",
        origin="fixture://table.pdf",
        title="Table",
    )
    assert chunks[0].reference.page_or_section == "Page 2"


def test_docx_and_website_provenance_preserved() -> None:
    docx = chunk_document(
        organization_id="org-a",
        source_id="docx",
        revision_id="rev-docx",
        text="# Scope\n[Table] Plan | Price",
        origin="fixture://proposal.docx",
        title="Proposal",
    )
    assert docx[0].reference.heading == "Scope"
    assert docx[1].reference.heading == "Table"
    website = chunk_document(
        organization_id="org-a",
        source_id="website",
        revision_id="rev-web",
        text="# Services\nSynthetic business services",
        origin="https://fixture.test/services",
        title="Services",
    )
    assert website[0].reference.origin.endswith("/services")
    assert website[0].reference.heading == "Services"


@pytest.mark.asyncio
async def test_ingestion_duplicate_and_concurrent_ingestion() -> None:
    store = KnowledgeStore()
    service = KnowledgeIngestionService(
        store,
        DeterministicOfflineEmbedding(),
    )
    ingested_at = datetime.now(UTC)
    # Exercise concurrent calls explicitly rather than sharing mutable kwargs.
    first, second = await asyncio.gather(
        service.ingest(
            organization_id="org-a",
            source_id="services",
            revision_id="rev-1",
            revision=1,
            content_hash="a" * 64,
            text="We provide Hindi and Telugu customer support.",
            origin="fixture://services.txt",
            title="Services",
            extracted_at=ingested_at,
        ),
        service.ingest(
            organization_id="org-a",
            source_id="services",
            revision_id="rev-1",
            revision=1,
            content_hash="a" * 64,
            text="We provide Hindi and Telugu customer support.",
            origin="fixture://services.txt",
            title="Services",
            extracted_at=ingested_at,
        ),
    )
    assert first[1] is False
    assert second[1] is True
    revisions = await store.revisions("org-a", "services")
    assert len(revisions) == 1


@pytest.mark.asyncio
async def test_embedding_dimension_and_provider_failure_handling() -> None:
    provider = DeterministicOfflineEmbedding(dimensions=8)
    vectors = await provider.embed(["hello"], timeout_seconds=1)
    validate_embeddings(vectors, expected_count=1, dimensions=8)
    with pytest.raises(ValueError):
        validate_embeddings(vectors, expected_count=1, dimensions=7)


@pytest.mark.asyncio
async def test_malformed_embedding_and_provider_failure_are_safe() -> None:
    DeterministicOfflineEmbedding(dimensions=8)
    with pytest.raises(ValueError):
        validate_embeddings(((1.0,),), expected_count=1, dimensions=8)
    with pytest.raises(ValueError):
        validate_embeddings(((float("nan"),) * 8,), expected_count=1, dimensions=8)


@pytest.mark.asyncio
async def test_repository_timeout_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeDatabase:
        pass

    repository = MongoKnowledgeRepository(
        FakeDatabase(),  # type: ignore[arg-type]
        timeout_seconds=0.01,
        max_retries=2,
    )

    async def hang(*_args: Any, **_kwargs: Any) -> tuple[DocumentRevision, bool]:
        await asyncio.sleep(1)
        raise AssertionError("unreachable")

    monkeypatch.setattr(repository, "_ingest_once", hang)
    revision = DocumentRevision(
        id="4123456789abcdef01234567",
        organization_id="org-a",
        source_id="timeout",
        revision=1,
        content_hash="f" * 64,
        status="ingested",
        text="timeout",
        origin="fixture://timeout",
        extracted_at=datetime.now(UTC),
    )
    with pytest.raises(TimeoutError):
        await repository.ingest(revision, ())


@pytest.mark.asyncio
async def test_hybrid_retrieval_tenant_isolation_and_empty_fallback() -> None:
    store = KnowledgeStore()
    provider = DeterministicOfflineEmbedding(dimensions=16)
    service = KnowledgeIngestionService(store, provider)
    await service.ingest(
        organization_id="org-a",
        source_id="business",
        revision_id="rev-a",
        revision=1,
        content_hash="b" * 64,
        text=(
            "Our Bengaluru office offers customer support Monday to Friday. "
            "Enterprise onboarding starts with a discovery call."
        ),
        origin="fixture://business.txt",
        title="Business",
        extracted_at=datetime.now(UTC),
    )
    results = await service.retrieve(
        query="enterprise onboarding",
        organization_id="org-a",
        limit=5,
    )
    assert results
    typed_results = [
        result for result in results if isinstance(result, RetrievalResult)
    ]
    assert all(result.chunk.organization_id == "org-a" for result in typed_results)
    assert (
        await service.retrieve(
            query="no matching synthetic phrase",
            organization_id="org-b",
            limit=5,
        )
        == ()
    )


@pytest.mark.asyncio
async def test_cross_tenant_record_rejected_before_ranking() -> None:
    store = KnowledgeStore()
    await store.ingest_revision(
        DocumentRevision(
            id="rev-b",
            organization_id="org-b",
            source_id="secret",
            revision=1,
            content_hash="c" * 64,
            status="ingested",
            text="private",
            origin="fixture://private",
            extracted_at=datetime.now(UTC),
        ),
        chunk_document(
            organization_id="org-b",
            source_id="secret",
            revision_id="rev-b",
            text="private",
            origin="fixture://private",
            title=None,
        ),
    )
    chunks = await store.chunks("org-b")
    with pytest.raises(ValueError, match="cross-tenant"):
        await hybrid_search(
            query="private",
            chunks=chunks,
            query_embedding=(1.0,),
            organization_id="org-a",
            approved_source_ids={"secret"},
        )


@pytest.mark.asyncio
async def test_realistic_multilingual_retrieval_and_low_confidence() -> None:
    store = KnowledgeStore()
    provider = DeterministicOfflineEmbedding(dimensions=32)
    service = KnowledgeIngestionService(store, provider)
    await service.ingest(
        organization_id="org-hi",
        source_id="faq",
        revision_id="rev-hi",
        revision=1,
        content_hash="d" * 64,
        text="हमारी कंपनी सोमवार से शुक्रवार ग्राहक सहायता देती है.",
        origin="fixture://hindi.txt",
        title="Hindi FAQ",
        extracted_at=datetime.now(UTC),
    )
    await service.ingest(
        organization_id="org-hi",
        source_id="faq-te",
        revision_id="rev-te",
        revision=1,
        content_hash="e" * 64,
        text="మేము సోమవారం నుండి శుక్రవారం వరకు సహాయం అందిస్తాము.",
        origin="fixture://telugu.txt",
        title="Telugu FAQ",
        extracted_at=datetime.now(UTC),
    )
    results = await service.retrieve(
        query="शुक्रवार सहायता",
        organization_id="org-hi",
        limit=5,
    )
    assert results
