from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence

from .models import KnowledgeChunk, RetrievalResult


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\w+", text.casefold(), flags=re.UNICODE))


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("vector dimension mismatch")
    denominator = math.sqrt(sum(v * v for v in left)) * math.sqrt(
        sum(v * v for v in right)
    )
    return (
        sum(a * b for a, b in zip(left, right, strict=True)) / denominator
        if denominator
        else 0.0
    )


class BM25Index:
    def __init__(self, chunks: Sequence[KnowledgeChunk]) -> None:
        self.chunks = tuple(chunks)
        self.documents = tuple(_tokens(chunk.text) for chunk in chunks)
        self.average_length = (
            sum(map(len, self.documents)) / len(self.documents) if self.documents else 0
        )
        self.document_frequency: Counter[str] = Counter()
        for document in self.documents:
            self.document_frequency.update(set(document))

    def search(self, query: str, limit: int) -> list[tuple[KnowledgeChunk, float]]:
        if not self.documents:
            return []
        query_tokens = _tokens(query)
        scores: list[tuple[KnowledgeChunk, float]] = []
        for chunk, document in zip(self.chunks, self.documents, strict=True):
            frequencies = Counter(document)
            length_norm = (
                1.0
                - 0.75
                + 0.75
                * (len(document) / self.average_length if self.average_length else 1)
            )
            score = 0.0
            for token in set(query_tokens):
                frequency = frequencies[token]
                if not frequency:
                    continue
                document_count = self.document_frequency[token]
                inverse_frequency = math.log(
                    1
                    + (len(self.documents) - document_count + 0.5)
                    / (document_count + 0.5)
                )
                score += inverse_frequency * (
                    frequency * 2.2 / (frequency + 1.2 * length_norm)
                )
            if score > 0:
                scores.append((chunk, score))
        scores.sort(key=lambda item: (-item[1], item[0].id))
        return scores[:limit]


def reciprocal_rank_fusion(
    rankings: Iterable[Sequence[tuple[KnowledgeChunk, float]]],
    *,
    limit: int,
    k: int = 60,
) -> list[tuple[KnowledgeChunk, float]]:
    fused: dict[str, float] = {}
    chunks: dict[str, KnowledgeChunk] = {}
    for ranking in rankings:
        for rank, (chunk, _score) in enumerate(ranking, start=1):
            chunks[chunk.id] = chunk
            fused[chunk.id] = fused.get(chunk.id, 0.0) + 1.0 / (k + rank)
    return [
        (chunks[chunk_id], score)
        for chunk_id, score in sorted(
            fused.items(), key=lambda item: (-item[1], item[0])
        )[:limit]
    ]


def validate_chunk_scope(
    chunks: Iterable[KnowledgeChunk],
    *,
    organization_id: str,
    approved_source_ids: set[str] | None,
) -> tuple[KnowledgeChunk, ...]:
    result: list[KnowledgeChunk] = []
    for chunk in chunks:
        if chunk.organization_id != organization_id:
            raise ValueError("cross-tenant retrieval record")
        if (
            approved_source_ids is not None
            and chunk.source_id not in approved_source_ids
        ):
            raise ValueError("unapproved source retrieval record")
        result.append(chunk)
    return tuple(result)


async def hybrid_search(
    *,
    query: str,
    chunks: Sequence[KnowledgeChunk],
    query_embedding: tuple[float, ...],
    organization_id: str,
    approved_source_ids: set[str],
    limit: int = 10,
    lexical_weight: float = 0.5,
    vector_weight: float = 0.5,
) -> tuple[RetrievalResult, ...]:
    del lexical_weight, vector_weight
    if limit < 1 or limit > 100:
        raise ValueError("invalid retrieval limit")
    scoped = validate_chunk_scope(
        chunks,
        organization_id=organization_id,
        approved_source_ids=approved_source_ids,
    )
    lexical = BM25Index(scoped).search(query, limit * 4)
    vectors: list[tuple[KnowledgeChunk, float]] = []
    for chunk in scoped:
        if chunk.embedding is not None:
            vectors.append((chunk, cosine(query_embedding, chunk.embedding)))
    vectors.sort(key=lambda item: (-item[1], item[0].id))
    vectors = vectors[: limit * 4]
    fused = reciprocal_rank_fusion((lexical, vectors), limit=limit)
    lexical_scores = {chunk.id: score for chunk, score in lexical}
    vector_scores = {chunk.id: score for chunk, score in vectors}
    return tuple(
        RetrievalResult(
            chunk=chunk,
            score=score,
            lexical_score=lexical_scores.get(chunk.id, 0),
            vector_score=vector_scores.get(chunk.id, 0),
            reference=chunk.reference,
        )
        for chunk, score in fused
    )
