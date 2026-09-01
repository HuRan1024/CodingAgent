"""Model provider contracts independent of vendor SDKs."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from coding_agent.cancellation import CancellationToken
from coding_agent.models.capabilities import ModelCapabilities
from coding_agent.models.types import JsonValue, Message, ModelResponse

if TYPE_CHECKING:
    from coding_agent.models.streaming import ModelStreamEvent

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
    @property
    def capabilities(self) -> ModelCapabilities: ...

    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
        cancellation_token: CancellationToken,
    ) -> Iterator[ModelStreamEvent]: ...


def collect_response(
    provider: ModelProvider,
    messages: Sequence[Message],
    tools: Sequence[ToolSchema],
    *,
    cancellation_token: CancellationToken | None = None,
    on_event: Callable[[ModelStreamEvent], object] | None = None,
) -> ModelResponse:
    """Collect exactly one provider stream into a validated response."""

    from coding_agent.models.streaming import ModelStreamAssembler

    token = cancellation_token or CancellationToken()
    assembler = ModelStreamAssembler()
    if token.cancelled:
        assembler.cancel()
        return assembler.finish()
    for event in provider.stream(messages, tools, token):
        assembler.accept(event)
        if on_event is not None:
            on_event(event)
        if token.cancelled:
            assembler.cancel()
    return assembler.finish()
