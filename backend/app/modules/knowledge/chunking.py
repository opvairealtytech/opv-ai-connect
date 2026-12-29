from __future__ import annotations

import re
from dataclasses import dataclass

from .models import ChunkReference, KnowledgeChunk


@dataclass(frozen=True)
class ChunkingConfig:
    target_characters: int = 900
    overlap_characters: int = 120
    max_chunks: int = 500


def _heading(line: str) -> str | None:
    stripped = line.strip()
    if re.match(r"^(#{1,6})\s+\S", stripped):
        return re.sub(r"^#{1,6}\s+", "", stripped)
    if stripped.startswith("[Table]"):
        return "Table"
    if stripped and len(stripped) <= 100 and stripped.endswith(":"):
        return stripped[:-1]
    return None


def chunk_document(
    *,
    organization_id: str,
    source_id: str,
    revision_id: str,
    text: str,
    origin: str,
    title: str | None,
    config: ChunkingConfig = ChunkingConfig(),
    page_or_section: str | None = None,
) -> tuple[KnowledgeChunk, ...]:
    if (
        config.target_characters < 100
        or not 0 <= config.overlap_characters < config.target_characters
    ):
        raise ValueError("invalid chunking configuration")
    blocks = re.split(r"\n\s*\n", text.strip())
    pieces: list[tuple[str, str | None, str | None]] = []
    heading: str | None = None
    reference_page = page_or_section
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        table_positions = [
            index for index, line in enumerate(lines) if line.startswith("[Table]")
        ]
        if table_positions:
            prefix = lines[: table_positions[0]]
            if prefix:
                prefix_text = " ".join(prefix)
                prefix_heading = _heading(prefix[0])
                if prefix_heading:
                    pieces.append((prefix_text, prefix_heading, reference_page))
                else:
                    pieces.append((prefix_text, heading, reference_page))
            for table_line in lines[table_positions[0] :]:
                pieces.append(
                    (
                        table_line.removeprefix("[Table]").strip(),
                        "Table",
                        reference_page,
                    )
                )
            continue
        page_match = re.match(r"^\[Page\s+([0-9]+)\]", lines[0])
        if page_match:
            reference_page = f"Page {page_match[1]}"
            lines[0] = re.sub(r"^\[Page\s+[0-9]+\]\s*", "", lines[0])
        detected = _heading(lines[0])
        if detected:
            heading = detected
            lines = lines[1:] or [lines[0]]
        pieces.append((" ".join(lines), heading, reference_page))

    chunks: list[tuple[str, str | None, str | None]] = []
    for block, block_heading, block_reference in pieces:
        if len(block) <= config.target_characters:
            chunks.append((block, block_heading, block_reference))
            continue
        start = 0
        while start < len(block):
            end = min(len(block), start + config.target_characters)
            if end < len(block):
                boundary = max(
                    block.rfind(" ", start, end), block.rfind("\n", start, end)
                )
                if boundary > start:
                    end = boundary
            chunks.append((block[start:end].strip(), block_heading, block_reference))
            if end >= len(block):
                break
            start = max(end - config.overlap_characters, start + 1)

    if len(chunks) > config.max_chunks:
        raise ValueError("chunk count limit exceeded")
    result: list[KnowledgeChunk] = []
    for ordinal, (chunk_text, chunk_heading, chunk_reference) in enumerate(chunks):
        if not chunk_text:
            continue
        reference = ChunkReference(
            origin=origin,
            title=title,
            heading=chunk_heading,
            page_or_section=chunk_reference,
            ordinal=ordinal,
        )
        result.append(
            KnowledgeChunk(
                id=f"{revision_id}:{ordinal}",
                organization_id=organization_id,
                source_id=source_id,
                revision_id=revision_id,
                chunk_ordinal=ordinal,
                text=chunk_text,
                reference=reference,
            )
        )
    return tuple(result)
