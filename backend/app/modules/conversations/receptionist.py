from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from .knowledge import BusinessKnowledge
from .models import ConversationMessage, MessageRole, ModelResponse, ToolRequest
from .tools import ToolArguments


class AvailabilityArguments(ToolArguments):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field(pattern=r"^\d{2}:\d{2}$")


class BookingArguments(ToolArguments):
    operation_key: str = Field(min_length=8, max_length=128)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field(pattern=r"^\d{2}:\d{2}$")
    customer_name: str = Field(min_length=1, max_length=80)


class RescheduleArguments(ToolArguments):
    operation_key: str = Field(min_length=8, max_length=128)
    appointment_id: str = Field(min_length=1, max_length=128)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field(pattern=r"^\d{2}:\d{2}$")


class CancellationArguments(ToolArguments):
    operation_key: str = Field(min_length=8, max_length=128)
    appointment_id: str = Field(min_length=1, max_length=128)


class HandoffArguments(ToolArguments):
    reason: str = Field(min_length=1, max_length=200)


@dataclass
class Appointment:
    appointment_id: str
    tenant_id: str
    agent_id: str
    date: str
    time: str
    customer_name: str


class SimulatedAppointments:
    def __init__(self) -> None:
        self.appointments: dict[str, Appointment] = {}
        self.operations: dict[str, object] = {}

    def availability(
        self, tenant_id: str, agent_id: str, date: str, time: str
    ) -> dict[str, object]:
        occupied = any(
            a.tenant_id == tenant_id
            and a.agent_id == agent_id
            and a.date == date
            and a.time == time
            for a in self.appointments.values()
        )
        unavailable = time == "12:00" or time == "13:00"
        return {"available": not occupied and not unavailable}

    def book(
        self,
        arguments: Mapping[str, Any],
        tenant_id: str,
        agent_id: str,
    ) -> dict[str, object]:
        key = str(arguments["operation_key"])
        if key in self.operations:
            return {"idempotent": True, "appointment": self.operations[key]}
        if not self.availability(
            tenant_id, agent_id, str(arguments["date"]), str(arguments["time"])
        )["available"]:
            return {"status": "unavailable"}
        appointment_id = f"appt-{len(self.appointments) + 1}"
        appointment = Appointment(
            appointment_id,
            tenant_id,
            agent_id,
            str(arguments["date"]),
            str(arguments["time"]),
            str(arguments["customer_name"]),
        )
        self.appointments[appointment_id] = appointment
        self.operations[key] = appointment_id
        return {"status": "booked", "appointment_id": appointment_id}

    def reschedule(
        self,
        arguments: Mapping[str, Any],
        tenant_id: str,
        agent_id: str,
    ) -> dict[str, object]:
        key = str(arguments["operation_key"])
        if key in self.operations:
            return {"idempotent": True, "appointment_id": self.operations[key]}
        appointment = self.appointments.get(str(arguments["appointment_id"]))
        if (
            appointment is None
            or appointment.tenant_id != tenant_id
            or appointment.agent_id != agent_id
        ):
            return {"status": "not_found"}
        if not self.availability(
            tenant_id, agent_id, str(arguments["date"]), str(arguments["time"])
        )["available"]:
            return {"status": "unavailable"}
        appointment.date = str(arguments["date"])
        appointment.time = str(arguments["time"])
        self.operations[key] = appointment.appointment_id
        return {"status": "rescheduled", "appointment_id": appointment.appointment_id}

    def cancel(
        self,
        arguments: Mapping[str, Any],
        tenant_id: str,
        agent_id: str,
    ) -> dict[str, object]:
        key = str(arguments["operation_key"])
        if key in self.operations:
            return {"idempotent": True, "appointment_id": self.operations[key]}
        appointment = self.appointments.get(str(arguments["appointment_id"]))
        if (
            appointment is None
            or appointment.tenant_id != tenant_id
            or appointment.agent_id != agent_id
        ):
            return {"status": "not_found"}
        del self.appointments[appointment.appointment_id]
        self.operations[key] = appointment.appointment_id
        return {"status": "cancelled", "appointment_id": appointment.appointment_id}


def receptionist_instruction() -> str:
    return (
        "You are a synthetic AI receptionist. State that you are an AI assistant "
        "at the start of a conversation. Use only approved knowledge. Ask concise "
        "clarifying questions. Never invent facts or claim a real appointment. "
        "Consequential appointment changes require explicit confirmation."
    )


def _extract_date(text: str) -> str | None:
    match = re.search(r"\b\d{4}-\d{2}-\d{2}\b", text)
    return match.group(0) if match else None


def _extract_time(text: str) -> str | None:
    match = re.search(r"\b\d{1,2}:\d{2}\b", text)
    if not match:
        return None
    value = match.group(0)
    return value if len(value) == 5 else f"0{value}"


class DeterministicReceptionistProvider:
    def __init__(self, appointments: SimulatedAppointments) -> None:
        self.appointments = appointments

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
                if message.role == MessageRole.USER
            ),
            "",
        ).lower()
        # Only a result following the current user message answers this turn.
        tool_messages = []
        for message in reversed(messages):
            if message.role == MessageRole.USER:
                break
            if message.role == MessageRole.TOOL:
                tool_messages.append(message)
                break
        if tool_messages:
            last_tool = tool_messages[-1]
            call_id = str(last_tool.metadata.get("call_id", ""))
            if "status" in last_tool.content.lower() and (
                ("reschedule" in latest and call_id.startswith("reschedule-"))
                or ("cancel" in latest and call_id.startswith("cancel-"))
                or (
                    "confirm" in latest
                    and "book" in latest
                    and call_id.startswith("book-")
                )
            ):
                return ModelResponse(
                    text="The simulated appointment action completed successfully."
                )
        if "confirm" in latest and "reschedule" in latest:
            date = _extract_date(latest)
            time = _extract_time(latest)
            appointment_match = re.search(r"appt-[a-z0-9-]+", latest)
            appointment_id = (
                appointment_match.group(0) if appointment_match else "unknown"
            )
            if date is not None and time is not None:
                return ModelResponse(
                    tool_requests=(
                        ToolRequest(
                            call_id=f"reschedule-{appointment_id}",
                            name="appointment_reschedule",
                            arguments={
                                "operation_key": (
                                    f"reschedule-{appointment_id}-{date}-{time}"
                                ),
                                "appointment_id": appointment_id,
                                "date": date,
                                "time": time,
                            },
                        ),
                    )
                )
        if "confirm" in latest and "cancel" in latest:
            appointment_match = re.search(r"appt-[a-z0-9-]+", latest)
            appointment_id = (
                appointment_match.group(0) if appointment_match else "unknown"
            )
            return ModelResponse(
                tool_requests=(
                    ToolRequest(
                        call_id=f"cancel-{appointment_id}",
                        name="appointment_cancel",
                        arguments={
                            "operation_key": f"cancel-{appointment_id}",
                            "appointment_id": appointment_id,
                        },
                    ),
                )
            )
        if "confirm" in latest and "book" in latest:
            date = _extract_date(latest)
            time = _extract_time(latest)
            if date is not None and time is not None:
                name_match = re.search(r"name\s+([a-z][a-z '-]{1,79})", latest)
                name = name_match.group(1).strip().title() if name_match else "Customer"
                return ModelResponse(
                    tool_requests=(
                        ToolRequest(
                            call_id=f"book-{date}-{time}",
                            name="appointment_book",
                            arguments={
                                "operation_key": f"book-{date}-{time}-{name}",
                                "date": date,
                                "time": time,
                                "customer_name": name,
                            },
                        ),
                    )
                )
        if tool_messages:
            tool_message = tool_messages[-1]
            content = tool_message.content.lower()
            if "available" in content and "false" in content:
                return ModelResponse(
                    text="That simulated time is unavailable. Please choose another."
                )
            if "available" in content and "true" in content:
                return ModelResponse(
                    text="The simulated slot is available. I need explicit "
                    "confirmation before booking."
                )
            if "status" in content:
                return ModelResponse(
                    text="The simulated appointment action completed successfully."
                )

        if "human" in latest or "agent" in latest or "escalat" in latest:
            return ModelResponse(
                text="I’ll request a handoff to the configured human team. "
                "This prototype does not place a real call."
            )

        date = _extract_date(latest)
        time = _extract_time(latest)
        if "available" in latest or "appointment" in latest or "book" in latest:
            if date is None or time is None:
                return ModelResponse(
                    text="Please provide a date in YYYY-MM-DD and time in HH:MM."
                )
            if "check" in latest or "available" in latest:
                return ModelResponse(
                    tool_requests=(
                        ToolRequest(
                            call_id=f"availability-{date}-{time}",
                            name="appointment_availability",
                            arguments={"date": date, "time": time},
                        ),
                    )
                )
            if "book" in latest:
                return ModelResponse(
                    text="I can simulate a booking. Reply with 'confirm book', "
                    "the date and time, and customer name."
                )

        if "reschedule" in latest or "cancel" in latest:
            if "confirm" not in latest:
                return ModelResponse(text="Please explicitly confirm this change.")
            appointment_match = re.search(r"appt-[a-z0-9-]+", latest)
            appointment_id = (
                appointment_match.group(0) if appointment_match else "unknown"
            )
            if "reschedule" in latest:
                if date is None or time is None:
                    return ModelResponse(
                        text="Please provide the appointment ID and new date/time."
                    )
                return ModelResponse(
                    tool_requests=(
                        ToolRequest(
                            call_id=f"reschedule-{appointment_id}",
                            name="appointment_reschedule",
                            arguments={
                                "operation_key": (
                                    f"reschedule-{appointment_id}-{date}-{time}"
                                ),
                                "appointment_id": appointment_id,
                                "date": date,
                                "time": time,
                            },
                        ),
                    )
                )
            return ModelResponse(
                tool_requests=(
                    ToolRequest(
                        call_id=f"cancel-{appointment_id}",
                        name="appointment_cancel",
                        arguments={
                            "operation_key": f"cancel-{appointment_id}",
                            "appointment_id": appointment_id,
                        },
                    ),
                )
            )

        if "hello" in latest or "hi " in latest or latest.startswith("hi"):
            return ModelResponse(
                text="Hello, I’m an AI receptionist for "
                + next(
                    (
                        line.split(": ", 1)[1]
                        for line in system_instruction.splitlines()
                        if line.startswith("Business identity:")
                    ),
                    "this business",
                )
                + ". How can I help?"
            )
        if any(word in latest for word in ("hour", "open", "close")):
            return ModelResponse(text=_fact_line(system_instruction, "Business hours"))
        if (
            "location" in latest
            or "address" in latest
            or "where" in latest
            or "office" in latest
        ):
            return ModelResponse(text=_fact_line(system_instruction, "Location"))
        if "service" in latest:
            return ModelResponse(text=_fact_line(system_instruction, "Services"))
        if "holiday" in latest:
            return ModelResponse(
                text=_fact_line(system_instruction, "Holiday closures")
            )
        if "faq" in latest:
            return ModelResponse(
                text=_fact_line(system_instruction, "Frequently asked questions")
            )
        return ModelResponse(
            text="I don’t have enough approved information for that request. "
            "I can help with business information or appointments, or arrange "
            "human escalation."
        )


def _fact_line(system_instruction: str, label: str) -> str:
    for line in system_instruction.splitlines():
        if line.startswith(f"{label}:"):
            return line
    return f"{label}: not provided"


def synthetic_knowledge() -> BusinessKnowledge:
    return BusinessKnowledge(
        tenant_id="tenant-demo",
        agent_id="receptionist-demo",
        identity="Demo Realty Office",
        services=("Property enquiries", "Site visits"),
        business_hours="Monday-Friday 09:00-18:00",
        holiday_closures=("2027-01-26",),
        location="Demo address 1, Bengaluru",
        faqs={"Do you offer virtual visits?": "Yes, subject to confirmation."},
        escalation="Reception desk",
    )
