from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from .models import ConversationMessage, ModelResponse


class ModelProvider(Protocol):
    async def generate(
        self,
        *,
        system_instruction: str,
        messages: Sequence[ConversationMessage],
        tools: Sequence[Mapping[str, object]],
    ) -> ModelResponse: ...
