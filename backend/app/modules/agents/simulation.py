"""Compile an approved V9 snapshot into bounded, offline H1 components."""

import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from app.modules.agents.models import AgentConfiguration, AgentTemplate
from app.modules.agents.runtime import load_published_configuration
from app.modules.agents.schemas import AgentCreate
from app.modules.conversations.engine import ConversationEngine
from app.modules.conversations.knowledge import BusinessKnowledge, KnowledgeRetriever
from app.modules.conversations.models import EngineError, RuntimeConfig
from app.modules.conversations.receptionist import (
    AvailabilityArguments,
    BookingArguments,
    CancellationArguments,
    RescheduleArguments,
    SimulatedAppointments,
    receptionist_instruction,
)
from app.modules.conversations.tools import ToolDefinition, ToolRegistry


@dataclass(frozen=True)
class SimulationPolicy:
    """One server-side approval per organization and agent. Replace to revoke."""

    allowed_tools: frozenset[str] = frozenset()
    facts: Mapping[str, BusinessKnowledge] = field(default_factory=dict)
    knowledge_source_pins: Mapping[str, str] = field(default_factory=dict)
    knowledge_retriever: KnowledgeRetriever | None = None


_PURPOSES = {
    AgentTemplate.RECEPTIONIST: "inbound_reception",
    AgentTemplate.SALES: "outbound_sales",
    AgentTemplate.CALLBACK: "instant_callback",
    AgentTemplate.CHATBOT: "website_chat",
    AgentTemplate.SUPPORT: "customer_support",
    AgentTemplate.CUSTOM: "custom",
}

_LIMITS = {
    "max_context_messages": 12,
    "max_context_chars": 12000,
    "max_tool_iterations": 6,
    "turn_timeout_seconds": 5,
}


def _registry(
    config: AgentConfiguration, policy: SimulationPolicy, store: SimulatedAppointments
) -> ToolRegistry:
    def availability(args: Mapping[str, object], tenant: str, agent: str) -> object:
        return store.availability(tenant, agent, str(args["date"]), str(args["time"]))

    catalog: dict[
        str, tuple[type[BaseModel], Callable[[Mapping[str, object], str, str], object]]
    ] = {
        "appointment_availability": (AvailabilityArguments, availability),
        "appointment_book": (BookingArguments, store.book),
        "appointment_reschedule": (RescheduleArguments, store.reschedule),
        "appointment_cancel": (CancellationArguments, store.cancel),
    }
    registry = ToolRegistry()
    for name in config.tool_refs:
        if (
            config.template != AgentTemplate.RECEPTIONIST
            or name not in catalog
            or name not in policy.allowed_tools
        ):
            raise EngineError("Tool unavailable")
        arguments, handler = catalog[name]
        registry.register(
            ToolDefinition(
                name,
                "Offline simulation only",
                arguments,
                consequential=name != "appointment_availability",
            ),
            handler,
        )
    return registry


def _summary(data: dict[str, object], default: str) -> str:
    if not data:
        return default
    value = data.get("summary")
    if (
        set(data) != {"summary"}
        or not isinstance(value, str)
        or not value.strip()
        or len(value) > 512
    ):
        raise EngineError("Invalid structured facts")
    return value


def _knowledge(
    config: AgentConfiguration, policy: SimulationPolicy, tenant: str, agent: str
) -> BusinessKnowledge:
    facts = BusinessKnowledge(tenant, agent, config.name)
    if config.knowledge_refs:
        if len(config.knowledge_refs) != 1:
            raise EngineError("Expected one approved fact set")
        if policy.knowledge_source_pins:
            facts = policy.facts.get(
                config.knowledge_refs[0],
                BusinessKnowledge(tenant, agent, config.name),
            )
        else:
            facts = policy.facts[config.knowledge_refs[0]]
        if (facts.tenant_id, facts.agent_id) != (tenant, agent):
            raise EngineError("Knowledge unavailable")
    result = replace(
        facts,
        faqs=dict(facts.faqs),
        business_hours=_summary(config.business_hours, facts.business_hours),
        escalation=_summary(config.escalation, facts.escalation),
    )
    # H1 mock providers address facts by line label.
    if not policy.knowledge_source_pins and (
        len(result.facts_text()) > 8192 or len(result.facts_text().splitlines()) != 7
    ):
        raise EngineError("Invalid knowledge")
    return result


def compile_simulation(
    config: AgentConfiguration,
    policy: SimulationPolicy,
    tenant: str,
    agent: str,
    authorize: Callable[[], Awaitable[None]],
) -> ConversationEngine:
    AgentCreate.model_validate(config, from_attributes=True)
    if policy.knowledge_source_pins:
        if policy.knowledge_retriever is None:
            raise EngineError("Pinned knowledge requires an approved retriever")
        if set(config.knowledge_revisions or config.knowledge_refs) != set(
            policy.knowledge_source_pins
        ):
            raise EngineError("Knowledge references do not match pinned sources")
    profiles = {"mock/text", f"mock/{config.template.value}"}
    if config.template == AgentTemplate.RECEPTIONIST:
        profiles.add("mock/desk")
    if (
        config.model_profile_ref not in profiles
        or config.voice_profile_ref is not None
        or config.capabilities != ("text",)
        or _PURPOSES[config.template] != config.purpose
        or not all(config.language_preferences)
        or len(set(config.tool_refs)) != len(config.tool_refs)
    ):
        raise EngineError("Unsupported simulation profile")
    # These approved labels need no local tzdata for static text simulation.
    if config.timezone not in {"UTC", "Asia/Kolkata"}:
        ZoneInfo(config.timezone)
    if any(
        not 1 <= value <= _LIMITS.get(key, 0)
        for key, value in config.execution_limits.items()
    ):
        raise EngineError("Invalid execution limits")
    if (
        set(config.usage_limits) - {"max_turns"}
        or not 1 <= config.usage_limits.get("max_turns", 100) <= 100
    ):
        raise EngineError("Unsupported usage limits")
    limits = _LIMITS | config.execution_limits
    runtime = RuntimeConfig(
        tenant,
        agent,
        locale=config.language_preferences[0],
        max_context_messages=limits["max_context_messages"],
        max_context_chars=limits["max_context_chars"],
        max_tool_iterations=limits["max_tool_iterations"],
        turn_timeout_seconds=limits["turn_timeout_seconds"],
    )
    facts = _knowledge(config, policy, tenant, agent)
    appointments = SimulatedAppointments()
    tools = _registry(config, policy, appointments)
    provider, knowledge = load_published_configuration(
        config, tenant_id=tenant, agent_id=agent, facts=facts
    )
    instruction = json.dumps(
        {
            "purpose": config.purpose,
            "instructions": config.system_instructions,
            "personality": config.personality,
            "policies": config.behavioral_policies,
            "locale": runtime.locale,
            "timezone": config.timezone,
        }
    )
    if len(instruction) > 32000:
        raise EngineError("Instruction limit exceeded")
    if config.template == AgentTemplate.RECEPTIONIST:
        instruction = receptionist_instruction() + "\n" + instruction
    return ConversationEngine(
        config=runtime,
        provider=provider,
        tools=tools,
        knowledge=knowledge,
        base_instruction=instruction,
        authorize=authorize,
        knowledge_retriever=policy.knowledge_retriever,
        knowledge_source_pins=policy.knowledge_source_pins,
    )
