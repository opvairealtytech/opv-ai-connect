from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.modules.agents.models import AgentConfiguration, AgentTemplate
from app.modules.conversations.knowledge import BusinessKnowledge, KnowledgeStore
from app.modules.conversations.models import (
    ConversationMessage,
    ModelResponse,
)
from app.modules.conversations.providers import ModelProvider
from app.modules.conversations.receptionist import (
    DeterministicReceptionistProvider,
    SimulatedAppointments,
)


class DeterministicTemplateProvider:
    def __init__(self, template: AgentTemplate) -> None:
        self.template = template

    async def generate(
        self,
        *,
        system_instruction: str,
        messages: Sequence[ConversationMessage],
        tools: Sequence[Mapping[str, object]],
    ) -> ModelResponse:
        del tools
        latest = next(
            (
                message.content
                for message in reversed(messages)
                if message.role.value == "user"
            ),
            "",
        )
        label = {
            AgentTemplate.SALES: "sales",
            AgentTemplate.CALLBACK: "instant callback",
            AgentTemplate.SUPPORT: "customer support",
            AgentTemplate.CHATBOT: "website chatbot",
            AgentTemplate.CUSTOM: "custom",
        }[self.template]
        facts = system_instruction.splitlines()
        identity = next(
            (
                line.removeprefix("Business identity: ")
                for line in facts
                if line.startswith("Business identity: ")
            ),
            "this business",
        )
        for keyword, field in (
            ("hours", "Business hours"),
            ("location", "Location"),
            ("services", "Services"),
            ("faq", "Frequently asked questions"),
        ):
            if keyword in latest.casefold():
                fact = next(
                    (line for line in facts if line.startswith(field + ":")),
                    "Not provided",
                )
                return ModelResponse(text=f"{label} | {identity} | {fact}")
        if not latest.strip():
            return ModelResponse(text=f"Hello, this is the offline {label} agent.")
        return ModelResponse(
            text=(
                f"{identity}: This deterministic {label} mock received a request. "
                "No "
                "external model or integration is enabled."
            )
        )


def load_published_configuration(
    configuration: AgentConfiguration,
    *,
    tenant_id: str = "published",
    agent_id: str = "published",
    facts: BusinessKnowledge | None = None,
) -> tuple[ModelProvider, KnowledgeStore]:
    """Pure offline adapter construction. Persistent callers must use the loader."""
    knowledge = facts or BusinessKnowledge(
        tenant_id=tenant_id,
        agent_id=agent_id,
        identity="Synthetic published business",
        services=("Synthetic service",),
        business_hours="Synthetic hours",
        holiday_closures=(),
        location="Synthetic location",
        faqs={},
        escalation="Synthetic human escalation",
    )
    if configuration.template == AgentTemplate.RECEPTIONIST:
        provider: ModelProvider = DeterministicReceptionistProvider(
            SimulatedAppointments()
        )
    else:
        provider = DeterministicTemplateProvider(configuration.template)
    return provider, KnowledgeStore((knowledge,))
