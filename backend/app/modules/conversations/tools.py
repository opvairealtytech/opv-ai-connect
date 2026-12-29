from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict

from .models import EngineError


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    arguments_type: type[BaseModel]
    consequential: bool = False


class ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolPolicyError(EngineError):
    pass


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        self._handlers: dict[
            str, Callable[[Mapping[str, Any], str, str], Awaitable[Any] | Any]
        ] = {}

    def register(
        self,
        definition: ToolDefinition,
        handler: Callable[[Mapping[str, Any], str, str], Awaitable[Any] | Any],
    ) -> None:
        self._tools[definition.name] = definition
        self._handlers[definition.name] = handler

    def allowed_names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def definition(self, name: str) -> ToolDefinition:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise ToolPolicyError("Tool is not allowed") from exc

    def normalize_arguments(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[dict[str, Any], str]:
        definition = self.definition(name)
        try:
            validated = definition.arguments_type.model_validate(arguments)
        except Exception as exc:
            raise ToolPolicyError("Invalid tool arguments") from exc
        normalized = validated.model_dump(mode="json")
        canonical = json.dumps(
            normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return normalized, canonical

    async def execute(
        self,
        name: str,
        arguments: Mapping[str, Any],
        *,
        tenant_id: str,
        agent_id: str,
        confirmed: bool = False,
    ) -> Any:
        definition = self.definition(name)
        try:
            validated = definition.arguments_type.model_validate(arguments)
        except Exception as exc:
            raise ToolPolicyError("Invalid tool arguments") from exc
        if definition.consequential and not confirmed:
            raise ToolPolicyError("Confirmation required")
        handler = self._handlers[name]
        result = handler(validated.model_dump(), tenant_id, agent_id)
        if hasattr(result, "__await__"):
            return await result
        return result
