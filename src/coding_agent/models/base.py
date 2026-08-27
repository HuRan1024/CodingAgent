"""Model provider contracts independent of vendor SDKs."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from coding_agent.models.types import JsonValue, Message, ModelResponse

ToolSchema = dict[str, JsonValue]


class ModelProviderError(RuntimeError):
    """Sanitized provider failure safe to expose to the agent core."""

    def __init__(
        self,
        error_type: str,
        *,
        retryable: bool,
        request_id: str | None = None,
        status_code: int | None = None,
    ) -> None:
        self.error_type = error_type
        self.retryable = retryable
        self.request_id = request_id
        self.status_code = status_code
        details = [error_type]
        if request_id is not None:
            details.append(f"request_id={request_id}")
        if status_code is not None:
            details.append(f"status_code={status_code}")
        super().__init__(f"model provider request failed ({', '.join(details)})")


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
