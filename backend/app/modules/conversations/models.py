from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class MessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True)
class ConversationMessage:
    role: MessageRole
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolConfirmation:
    token: str
    digest: str


@dataclass
class ConversationSession:
    tenant_id: str
    agent_id: str
    session_id: str
    status: ConversationStatus = ConversationStatus.ACTIVE
    messages: list[ConversationMessage] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)
    cancelled: bool = False
    _confirmations: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    def add(self, role: MessageRole, content: str, **metadata: Any) -> None:
        self.messages.append(ConversationMessage(role, content, metadata))

    def issue_confirmation(self, digest: str) -> ToolConfirmation:
        token = secrets.token_urlsafe(32)
        self._confirmations[token] = digest
        return ToolConfirmation(token=token, digest=digest)

    def consume_confirmation(self, confirmation: ToolConfirmation) -> bool:
        digest = self._confirmations.get(confirmation.token)
        if digest is None or digest != confirmation.digest:
            return False
        del self._confirmations[confirmation.token]
        return True


@dataclass(frozen=True)
class ToolRequest:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ModelResponse:
    text: str | None = None
    tool_requests: tuple[ToolRequest, ...] = ()
    finish_reason: str = "stop"


@dataclass(frozen=True)
class RuntimeConfig:
    tenant_id: str
    agent_id: str
    locale: str = "en-IN"
    max_context_messages: int = 12
    max_context_chars: int = 12000
    max_tool_iterations: int = 6
    turn_timeout_seconds: float = 5.0


class EngineError(Exception):
    pass


class CancellationError(EngineError):
    pass
