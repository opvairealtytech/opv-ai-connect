from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class BusinessKnowledge:
    tenant_id: str
    agent_id: str
    identity: str
    services: tuple[str, ...] = ()
    business_hours: str = ""
    holiday_closures: tuple[str, ...] = ()
    location: str = ""
    faqs: dict[str, str] = field(default_factory=dict)
    escalation: str = ""

    def facts_text(self) -> str:
        faqs = "; ".join(f"{q}: {a}" for q, a in self.faqs.items())
        return "\n".join(
            (
                f"Business identity: {self.identity}",
                f"Services: {', '.join(self.services) or 'not provided'}",
                f"Business hours: {self.business_hours or 'not provided'}",
                "Holiday closures: "
                f"{', '.join(self.holiday_closures) or 'none provided'}",
                f"Location: {self.location or 'not provided'}",
                f"Frequently asked questions: {faqs or 'none provided'}",
                f"Human escalation: {self.escalation or 'not provided'}",
            )
        )


class KnowledgeStore:
    def __init__(self, entries: tuple[BusinessKnowledge, ...]) -> None:
        self._entries = {(entry.tenant_id, entry.agent_id): entry for entry in entries}

    def get(self, tenant_id: str, agent_id: str) -> BusinessKnowledge | None:
        return self._entries.get((tenant_id, agent_id))


@dataclass(frozen=True)
class RetrievedKnowledgeContext:
    text: str
    references: tuple[str, ...] = ()


class KnowledgeRetriever(Protocol):
    async def retrieve(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        query: str,
        source_pins: Mapping[str, str],
    ) -> RetrievedKnowledgeContext: ...
