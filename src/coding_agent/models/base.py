"""Model provider contracts independent of vendor SDKs."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from coding_agent.models.types import JsonValue, Message, ModelResponse

ToolSchema = dict[str, JsonValue]


@dataclass(frozen=True, slots=True)
class ModelRequest:
    messages: tuple[Message, ...]
    tools: tuple[ToolSchema, ...]


class ModelProvider(Protocol):
    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
    ) -> ModelResponse: ...
