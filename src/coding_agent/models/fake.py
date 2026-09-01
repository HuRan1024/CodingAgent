"""Deterministic model provider used by local tests."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Iterable, Iterator, Sequence

from coding_agent.cancellation import CancellationToken
from coding_agent.models.base import (
    ModelProviderError,
    ModelRequest,
    ToolSchema,
    collect_response,
)
from coding_agent.models.capabilities import ModelCapabilities
from coding_agent.models.streaming import (
    ModelStreamEvent,
    finish_event,
    reasoning_delta,
    text_delta,
    tool_delta,
    tool_start,
    usage_event,
)
from coding_agent.models.types import Message, ModelResponse, _clone_json_value


class FakeModelExhaustedError(RuntimeError):
    """Raised when a deterministic fake has no response left."""


class FakeModelProvider:
    def __init__(
        self,
        responses: Iterable[ModelResponse | Iterable[ModelStreamEvent]],
        *,
        capabilities: ModelCapabilities | None = None,
    ) -> None:
        self._responses = deque(_normalize_response(response) for response in responses)
        self.requests: list[ModelRequest] = []
        self._capabilities = capabilities or ModelCapabilities(
            context_window_tokens=65_536,
            max_output_tokens=8_192,
            source="fake_default",
        )

    @property
    def capabilities(self) -> ModelCapabilities:
        return self._capabilities

    @property
    def remaining_responses(self) -> int:
        return len(self._responses)

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
    ) -> ModelResponse:
        return collect_response(self, messages, tools)

    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
        cancellation_token: CancellationToken,
    ) -> Iterator[ModelStreamEvent]:
        if not isinstance(cancellation_token, CancellationToken):
            raise TypeError("cancellation_token must be CancellationToken")
        if cancellation_token.cancelled:
            raise ModelProviderError("cancelled", retryable=False)
        message_snapshot = tuple(Message.from_dict(message.to_dict()) for message in messages)
        tool_snapshot = tuple(_clone_json_value(tool) for tool in tools if isinstance(tool, dict))
        if len(tool_snapshot) != len(tools):
            raise TypeError("tools must contain dictionaries")
        self.requests.append(ModelRequest(messages=message_snapshot, tools=tool_snapshot))
        if not self._responses:
            raise FakeModelExhaustedError("fake model has no responses remaining")
        events = self._responses.popleft()
        for event in events:
            if cancellation_token.cancelled:
                raise ModelProviderError("cancelled", retryable=False)
            yield ModelStreamEvent.from_dict(event.to_dict())


def _normalize_response(
    response: ModelResponse | Iterable[ModelStreamEvent],
) -> tuple[ModelStreamEvent, ...]:
    if isinstance(response, ModelResponse):
        events: list[ModelStreamEvent] = []
        if response.message.reasoning_content is not None:
            events.append(reasoning_delta(response.message.reasoning_content))
        if response.message.content is not None:
            events.append(text_delta(response.message.content))
        for index, call in enumerate(response.message.tool_calls):
            events.extend(
                (
                    tool_start(index=index, call_id=call.id, name=call.name),
                    tool_delta(
                        index=index,
                        arguments_delta=json.dumps(
                            call.arguments,
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=True,
                        ),
                    ),
                )
            )
        events.append(finish_event(response.finish_reason))
        events.append(usage_event(response.usage))
        return tuple(events)
    return tuple(ModelStreamEvent.from_dict(event.to_dict()) for event in response)
