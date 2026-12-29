from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

import pytest

from app.modules.conversations.engine import (
    ConversationEngine,
    summarize_session,
)
from app.modules.conversations.knowledge import KnowledgeStore
from app.modules.conversations.models import (
    ConversationMessage,
    ConversationSession,
    MessageRole,
    ModelResponse,
    RuntimeConfig,
    ToolRequest,
)
from app.modules.conversations.receptionist import (
    AvailabilityArguments,
    BookingArguments,
    CancellationArguments,
    DeterministicReceptionistProvider,
    RescheduleArguments,
    SimulatedAppointments,
    receptionist_instruction,
    synthetic_knowledge,
)
from app.modules.conversations.tools import (
    ToolDefinition,
    ToolPolicyError,
    ToolRegistry,
)


def build(
    tenant_id: str = "tenant-demo",
    agent_id: str = "receptionist-demo",
) -> tuple[
    ConversationEngine, ConversationSession, SimulatedAppointments, ToolRegistry
]:
    knowledge = replace(synthetic_knowledge(), tenant_id=tenant_id, agent_id=agent_id)
    appointments = SimulatedAppointments()
    tools = ToolRegistry()

    def availability(
        arguments: Mapping[str, object], tenant: str, agent: str
    ) -> object:
        return appointments.availability(
            tenant,
            agent,
            str(arguments["date"]),
            str(arguments["time"]),
        )

    tools.register(
        ToolDefinition(
            "appointment_availability", "Check availability", AvailabilityArguments
        ),
        availability,
    )
    tools.register(
        ToolDefinition(
            "appointment_book",
            "Book appointment",
            BookingArguments,
            consequential=True,
        ),
        appointments.book,
    )
    tools.register(
        ToolDefinition(
            "appointment_reschedule",
            "Reschedule appointment",
            RescheduleArguments,
            consequential=True,
        ),
        appointments.reschedule,
    )
    tools.register(
        ToolDefinition(
            "appointment_cancel",
            "Cancel appointment",
            CancellationArguments,
            consequential=True,
        ),
        appointments.cancel,
    )
    engine = ConversationEngine(
        config=RuntimeConfig(tenant_id=tenant_id, agent_id=agent_id),
        provider=DeterministicReceptionistProvider(appointments),
        tools=tools,
        knowledge=KnowledgeStore((knowledge,)),
        base_instruction=receptionist_instruction(),
    )
    session = ConversationSession(
        tenant_id=tenant_id,
        agent_id=agent_id,
        session_id=f"session-{agent_id}",
    )
    return engine, session, appointments, tools


@pytest.mark.parametrize(
    ("agent_id", "instruction"),
    (
        ("receptionist-demo", "Receptionist"),
        ("sales-demo", "Sales"),
        ("callback-demo", "Instant callback"),
        ("chatbot-demo", "Website chatbot"),
    ),
)
@pytest.mark.asyncio
async def test_same_engine_runs_independent_mock_configs(
    agent_id: str, instruction: str
) -> None:
    engine, session, _appointments, _tools = build(agent_id=agent_id)
    engine.base_instruction = f"{instruction} offline mock."
    response = await engine.turn(session, "hello")
    assert response.text
    assert session.agent_id == agent_id


def booking_arguments() -> dict[str, object]:
    return {
        "operation_key": "book-2027-02-10-10:30-Alex",
        "date": "2027-02-10",
        "time": "10:30",
        "customer_name": "Alex",
    }


@pytest.mark.asyncio
async def test_confirmation_rejects_changed_arguments() -> None:
    engine, session, _appointments, _tools = build()
    confirmation = engine.confirm_tool(
        session,
        "appointment_book",
        booking_arguments(),
        "book-2027-02-10-10:30-Alex",
    )
    changed = dict(booking_arguments())
    changed["time"] = "11:30"
    changed["operation_key"] = "book-2027-02-10-11:30-Alex"
    # Engine digests must differ; an implementation request is not issued here.
    changed_confirmation = engine.confirm_tool(
        session, "appointment_book", changed, str(changed["operation_key"])
    )
    assert confirmation.digest != changed_confirmation.digest


@pytest.mark.asyncio
async def test_cross_session_confirmation_is_rejected() -> None:
    engine, session, _appointments, _tools = build()
    confirmation = engine.confirm_tool(
        session,
        "appointment_book",
        booking_arguments(),
        "book-2027-02-10-10:30-Alex",
    )
    other = ConversationSession(
        tenant_id=session.tenant_id,
        agent_id=session.agent_id,
        session_id="other-session",
    )
    assert not other.consume_confirmation(confirmation)


@pytest.mark.asyncio
async def test_unauthorized_confirmation_is_rejected() -> None:
    engine, session, _appointments, _tools = build()
    from app.modules.conversations.models import ToolConfirmation

    unauthorized = ToolConfirmation("unknown", "unknown")
    assert not session.consume_confirmation(unauthorized)


@pytest.mark.asyncio
async def test_appointment_state_lifecycle() -> None:
    engine, session, appointments, _tools = build()
    args = booking_arguments()
    first = appointments.book(args, session.tenant_id, session.agent_id)
    appointment_id = str(first["appointment_id"])
    assert appointment_id in appointments.appointments
    rescheduled = appointments.reschedule(
        {
            "operation_key": "reschedule-1",
            "appointment_id": appointment_id,
            "date": "2027-02-11",
            "time": "11:30",
        },
        session.tenant_id,
        session.agent_id,
    )
    assert rescheduled["status"] == "rescheduled"
    stored = appointments.appointments[appointment_id]
    assert (stored.date, stored.time) == ("2027-02-11", "11:30")
    cancelled = appointments.cancel(
        {"operation_key": "cancel-1", "appointment_id": appointment_id},
        session.tenant_id,
        session.agent_id,
    )
    assert cancelled["status"] == "cancelled"
    assert appointment_id not in appointments.appointments


@pytest.mark.asyncio
async def test_unavailable_and_conflicting_slots() -> None:
    _engine, session, appointments, _tools = build()
    args = booking_arguments()
    assert (
        appointments.book(args, session.tenant_id, session.agent_id)["status"]
        == "booked"
    )
    assert (
        appointments.book(args, session.tenant_id, session.agent_id)["idempotent"]
        is True
    )
    conflicting = dict(args)
    conflicting["operation_key"] = "different-operation"
    assert (
        appointments.book(conflicting, session.tenant_id, session.agent_id)["status"]
        == "unavailable"
    )
    unavailable = dict(args)
    unavailable["operation_key"] = "lunch-operation"
    unavailable["time"] = "12:00"
    assert (
        appointments.availability(
            session.tenant_id, session.agent_id, "2027-02-12", "12:00"
        )["available"]
        is False
    )


class LoopProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def generate(
        self,
        *,
        system_instruction: str,
        messages: Sequence[ConversationMessage],
        tools: Sequence[Mapping[str, object]],
    ) -> ModelResponse:
        del system_instruction, messages, tools
        self.calls += 1
        return ModelResponse(
            text="loop",
            tool_requests=(),
        )


@pytest.mark.asyncio
async def test_repeated_requests_remain_bounded() -> None:
    knowledge = synthetic_knowledge()
    provider = LoopProvider()
    engine = ConversationEngine(
        config=RuntimeConfig(
            tenant_id=knowledge.tenant_id,
            agent_id=knowledge.agent_id,
            max_context_messages=2,
            max_context_chars=100,
            max_tool_iterations=2,
            turn_timeout_seconds=0.1,
        ),
        provider=provider,
        tools=ToolRegistry(),
        knowledge=KnowledgeStore((knowledge,)),
        base_instruction=receptionist_instruction(),
    )
    session = ConversationSession(
        tenant_id=knowledge.tenant_id,
        agent_id=knowledge.agent_id,
        session_id="bounded",
    )
    for _ in range(20):
        await engine.turn(session, "x" * 200)
    assert len(engine.bounded_context(session)) <= 2
    assert (
        sum(len(message.content) for message in engine.bounded_context(session)) <= 100
    )


@pytest.mark.asyncio
async def test_sanitized_conversation_summary() -> None:
    _engine, session, _appointments, _tools = build()
    session.add(MessageRole.USER, "Book appointment for customer@example.org")
    session.add(
        MessageRole.TOOL,
        "{'status': 'booked', 'appointment_id': 'appt-1'}",
        tool="appointment_book",
    )
    summary = summarize_session(session)
    assert "[redacted]" in str(summary["customer_intent"])
    outcomes = summary["action_outcomes"]
    assert isinstance(outcomes, list)
    assert "appointment_book: completed" in outcomes
    assert summary["next_steps"]


class BookingProvider:
    def __init__(self, arguments: dict[str, object]) -> None:
        self.arguments = arguments

    async def generate(
        self,
        *,
        system_instruction: str,
        messages: Sequence[ConversationMessage],
        tools: Sequence[Mapping[str, object]],
    ) -> ModelResponse:
        del system_instruction, tools
        if (
            any(message.role == MessageRole.TOOL for message in messages)
            and messages
            and messages[-1].role != MessageRole.USER
        ):
            return ModelResponse(text="completed")
        return ModelResponse(
            tool_requests=(
                ToolRequest(
                    call_id="booking-request",
                    name="appointment_book",
                    arguments=self.arguments,
                ),
            )
        )


@pytest.mark.asyncio
async def test_engine_enforces_changed_duplicate_and_cross_session_confirmations() -> (
    None
):
    knowledge = synthetic_knowledge()
    appointments = SimulatedAppointments()
    tools = ToolRegistry()
    tools.register(
        ToolDefinition(
            "appointment_book",
            "Book appointment",
            BookingArguments,
            consequential=True,
        ),
        appointments.book,
    )
    arguments: dict[str, object] = booking_arguments()
    provider = BookingProvider(arguments)
    engine = ConversationEngine(
        config=RuntimeConfig(
            tenant_id=knowledge.tenant_id,
            agent_id=knowledge.agent_id,
        ),
        provider=provider,
        tools=tools,
        knowledge=KnowledgeStore((knowledge,)),
        base_instruction=receptionist_instruction(),
    )
    session = ConversationSession(
        tenant_id=knowledge.tenant_id,
        agent_id=knowledge.agent_id,
        session_id="confirm-session",
    )

    original = engine.confirm_tool(
        session,
        "appointment_book",
        arguments,
        str(arguments["operation_key"]),
    )
    await engine.turn(session, "book", confirmed_tool_calls=(original,))
    with pytest.raises(ToolPolicyError):
        await engine.turn(session, "book again", confirmed_tool_calls=(original,))

    other = ConversationSession(
        tenant_id=session.tenant_id,
        agent_id=session.agent_id,
        session_id="other-confirm-session",
    )
    cross = engine.confirm_tool(
        other,
        "appointment_book",
        arguments,
        str(arguments["operation_key"]),
    )
    with pytest.raises(ToolPolicyError):
        await engine.turn(session, "cross replay", confirmed_tool_calls=(cross,))

    changed = dict(arguments)
    changed["time"] = "11:30"
    changed["operation_key"] = "book-2027-02-10-11:30-Alex"
    wrong = engine.confirm_tool(
        session,
        "appointment_book",
        changed,
        str(changed["operation_key"]),
    )
    with pytest.raises(ToolPolicyError):
        await engine.turn(session, "changed arguments", confirmed_tool_calls=(wrong,))
