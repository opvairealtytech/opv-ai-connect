from __future__ import annotations

from collections.abc import Iterable, Mapping

from .contracts import ExtractionStatus, FAQItem, NormalizedDocument, SourceType
from .extractors import _document


def normalize_faq(
    items: Iterable[FAQItem | Mapping[str, object]],
    *,
    organization_id: str,
    source_id: str,
    origin: str = "manual://faq",
) -> NormalizedDocument:
    normalized: list[str] = []
    for item in items:
        if isinstance(item, FAQItem):
            question, answer = item.question, item.answer
        elif isinstance(item, Mapping):
            question_value = item.get("question")
            answer_value = item.get("answer")
            if not isinstance(question_value, str) or not isinstance(answer_value, str):
                raise ValueError("FAQ question and answer must be strings")
            question = question_value
            answer = answer_value
        else:
            raise ValueError("unsupported FAQ item")
        if not question.strip() or not answer.strip():
            raise ValueError("FAQ question and answer are required")
        normalized.append(f"Q: {question.strip()}\nA: {answer.strip()}")
    if not normalized:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.FAQ,
            origin=origin,
            text="",
            status=ExtractionStatus.ERROR,
            errors=("empty_extraction",),
        )
    return _document(
        organization_id=organization_id,
        source_id=source_id,
        source_type=SourceType.FAQ,
        origin=origin,
        text="\n\n".join(normalized),
        status=ExtractionStatus.SUCCESS,
    )
