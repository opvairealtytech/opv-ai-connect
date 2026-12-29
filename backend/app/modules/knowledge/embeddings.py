from __future__ import annotations

import asyncio
import hashlib
import math
from collections.abc import Sequence


class EmbeddingProvider:
    model_identifier: str
    dimensions: int

    async def embed(
        self,
        texts: Sequence[str],
        *,
        timeout_seconds: float = 30,
    ) -> tuple[tuple[float, ...], ...]:
        del texts, timeout_seconds
        raise NotImplementedError


class DeterministicOfflineEmbedding(EmbeddingProvider):
    def __init__(self, dimensions: int = 64) -> None:
        if dimensions < 1 or dimensions > 4096:
            raise ValueError("invalid embedding dimensions")
        self.model_identifier = "offline-deterministic-v1"
        self.dimensions = dimensions

    async def embed(
        self,
        texts: Sequence[str],
        *,
        timeout_seconds: float = 30,
    ) -> tuple[tuple[float, ...], ...]:
        async def operation() -> tuple[tuple[float, ...], ...]:
            await asyncio.sleep(0)
            vectors: list[tuple[float, ...]] = []
            for text in texts:
                values = [0.0] * self.dimensions
                for token in text.casefold().split():
                    digest = hashlib.sha256(token.encode("utf-8")).digest()
                    for offset in range(0, len(digest), 2):
                        index = (
                            int.from_bytes(digest[offset : offset + 2], "big")
                            % self.dimensions
                        )
                        values[index] += 1.0
                norm = math.sqrt(sum(value * value for value in values))
                vectors.append(
                    tuple(value / norm for value in values) if norm else tuple(values)
                )
            return tuple(vectors)

        return await asyncio.wait_for(operation(), timeout=timeout_seconds)


def validate_embeddings(
    embeddings: Sequence[Sequence[float]],
    *,
    expected_count: int,
    dimensions: int,
) -> tuple[tuple[float, ...], ...]:
    if len(embeddings) != expected_count:
        raise ValueError("embedding count mismatch")
    result: list[tuple[float, ...]] = []
    for embedding in embeddings:
        if len(embedding) != dimensions:
            raise ValueError("embedding dimension mismatch")
        if not all(math.isfinite(float(value)) for value in embedding):
            raise ValueError("embedding contains non-finite values")
        result.append(tuple(float(value) for value in embedding))
    return tuple(result)
