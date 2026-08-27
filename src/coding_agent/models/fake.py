"""Deterministic model provider used by local tests."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Sequence

from coding_agent.models.base import ModelRequest, ToolSchema
from coding_agent.models.types import Message, ModelResponse, _clone_json_value


class FakeModelExhaustedError(RuntimeError):
    """Raised when a deterministic fake has no response left."""


class FakeModelProvider:
    def __init__(self, responses: Iterable[ModelResponse]) -> None:
        self._responses = deque(
            ModelResponse.from_dict(response.to_dict()) for response in responses
        )
        self.requests: list[ModelRequest] = []

    @property
    def remaining_responses(self) -> int:
        return len(self._responses)

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
    ) -> ModelResponse:
        message_snapshot = tuple(
            Message.from_dict(message.to_dict()) for message in messages
        )
        tool_snapshot = tuple(
            _clone_json_value(tool) for tool in tools if isinstance(tool, dict)
        )
        if len(tool_snapshot) != len(tools):
            raise TypeError("tools must contain dictionaries")
        self.requests.append(
            ModelRequest(messages=message_snapshot, tools=tool_snapshot)
        )
        if not self._responses:
            raise FakeModelExhaustedError("fake model has no responses remaining")
        response = self._responses.popleft()
        return ModelResponse.from_dict(response.to_dict())
