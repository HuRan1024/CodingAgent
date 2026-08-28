from __future__ import annotations

from collections import deque
from types import SimpleNamespace

import pytest

from coding_agent.models.base import ModelProviderError
from coding_agent.models.deepseek import DeepSeekProvider
from coding_agent.models.types import Message, MessageRole, ToolCall
from coding_agent.observability.events import EventKind, RecordingEventSink


class RecordingCompletions:
    def __init__(self, *outcomes: object) -> None:
        self.outcomes = deque(outcomes)
        self.requests: list[dict[str, object]] = []

    def create(self, **request: object) -> object:
        self.requests.append(request)
        outcome = self.outcomes.popleft()
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class RecordingClient:
    def __init__(self, *outcomes: object) -> None:
        self.completions = RecordingCompletions(*outcomes)
        self.chat = SimpleNamespace(completions=self.completions)


class StubApiError(Exception):
    def __init__(
        self,
        status_code: int,
        *,
        request_id: str = "request-test",
        message: str = "sensitive upstream detail",
    ) -> None:
        self.status_code = status_code
        self.request_id = request_id
        super().__init__(message)


class APIConnectionError(Exception):
    pass


def _tool_call(call_id: str, name: str, arguments: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _response(
    *,
    content: str | None,
    tool_calls: list[SimpleNamespace] | None = None,
    finish_reason: str | None = "stop",
) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=tool_calls),
                finish_reason=finish_reason,
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=11,
            completion_tokens=7,
            total_tokens=18,
        ),
    )


def test_provider_serializes_internal_messages_and_disables_thinking() -> None:
    client = RecordingClient(_response(content="done"))
    provider = DeepSeekProvider(client=client, model="deepseek-v4-flash")
    messages = [
        Message(role=MessageRole.SYSTEM, content="system"),
        Message(role=MessageRole.USER, content="inspect"),
        Message(
            role=MessageRole.ASSISTANT,
            content=None,
            tool_calls=[
                ToolCall(id="call-1", name="read_file", arguments={"path": "README.md"})
            ],
        ),
        Message(role=MessageRole.TOOL, content="contents", tool_call_id="call-1"),
    ]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read a file",
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
        }
    ]

    provider.complete(messages, tools)

    assert client.completions.requests == [
        {
            "model": "deepseek-v4-flash",
            "messages": [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "inspect"},
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {
                                "name": "read_file",
                                "arguments": '{"path":"README.md"}',
                            },
                        }
                    ],
                },
                {"role": "tool", "content": "contents", "tool_call_id": "call-1"},
            ],
            "tools": tools,
            "stream": False,
            "extra_body": {"thinking": {"type": "disabled"}},
        }
    ]


def test_provider_parses_text_finish_reason_and_usage() -> None:
    provider = DeepSeekProvider(
        client=RecordingClient(_response(content="finished", finish_reason="stop")),
        model="deepseek-v4-flash",
    )

    response = provider.complete([Message(role=MessageRole.USER, content="hello")], [])

    assert response.message.role is MessageRole.ASSISTANT
    assert response.message.content == "finished"
    assert response.message.tool_calls == []
    assert response.finish_reason == "stop"
    assert response.usage.to_dict() == {
        "prompt_tokens": 11,
        "completion_tokens": 7,
        "total_tokens": 18,
    }


def test_provider_parses_multiple_tool_calls() -> None:
    provider = DeepSeekProvider(
        client=RecordingClient(
            _response(
                content=None,
                tool_calls=[
                    _tool_call("call-1", "read_file", '{"path":"README.md"}'),
                    _tool_call("call-2", "run_command", '{"command":"pytest -q"}'),
                ],
                finish_reason="tool_calls",
            )
        ),
        model="deepseek-v4-flash",
    )

    response = provider.complete([Message(role=MessageRole.USER, content="inspect")], [])

    assert [call.to_dict() for call in response.message.tool_calls] == [
        {"id": "call-1", "name": "read_file", "arguments": {"path": "README.md"}},
        {"id": "call-2", "name": "run_command", "arguments": {"command": "pytest -q"}},
    ]
    assert response.finish_reason == "tool_calls"


@pytest.mark.parametrize("arguments", ["not-json", "[]", "null"])
def test_provider_rejects_tool_arguments_that_are_not_json_objects(arguments: str) -> None:
    provider = DeepSeekProvider(
        client=RecordingClient(
            _response(
                content=None,
                tool_calls=[_tool_call("call-1", "read_file", arguments)],
                finish_reason="tool_calls",
            )
        ),
        model="deepseek-v4-flash",
    )

    with pytest.raises(ModelProviderError) as caught:
        provider.complete([Message(role=MessageRole.USER, content="inspect")], [])

    assert caught.value.error_type == "invalid_response"
    assert caught.value.retryable is False
    assert arguments not in str(caught.value)


def test_provider_retries_recoverable_api_errors_with_increasing_delays() -> None:
    client = RecordingClient(
        StubApiError(429, request_id="request-rate-limit"),
        StubApiError(503, request_id="request-server"),
        _response(content="recovered"),
    )
    delays: list[float] = []
    provider = DeepSeekProvider(
        client=client,
        model="deepseek-v4-flash",
        sleep=delays.append,
    )

    response = provider.complete([Message(role=MessageRole.USER, content="retry")], [])

    assert response.message.content == "recovered"
    assert len(client.completions.requests) == 3
    assert delays == [0.5, 1.0]


def test_provider_emits_one_sanitized_event_for_each_actual_retry() -> None:
    client = RecordingClient(
        StubApiError(429, request_id="request-rate-limit"),
        StubApiError(503, request_id="request-server"),
        _response(content="recovered"),
    )
    delays: list[float] = []
    sink = RecordingEventSink(sensitive_values=["secret-value"])
    provider = DeepSeekProvider(
        client=client,
        model="deepseek-v4-flash",
        sleep=delays.append,
        event_sink=sink,
    )

    provider.complete([Message(role=MessageRole.USER, content="retry")], [])

    assert [event["kind"] for event in sink.events] == [
        EventKind.MODEL_RETRY.value,
        EventKind.MODEL_RETRY.value,
    ]
    assert [event["data"] for event in sink.events] == [
        {
            "attempt": 1,
            "next_attempt": 2,
            "delay_seconds": 0.5,
            "error_type": "rate_limit_error",
            "retryable": True,
            "request_id": "request-rate-limit",
            "status_code": 429,
        },
        {
            "attempt": 2,
            "next_attempt": 3,
            "delay_seconds": 1.0,
            "error_type": "server_error",
            "retryable": True,
            "request_id": "request-server",
            "status_code": 503,
        },
    ]
    assert "secret-value" not in str(sink.events)


def test_provider_retries_sdk_connection_errors() -> None:
    client = RecordingClient(APIConnectionError("connection detail"), _response(content="ok"))
    delays: list[float] = []
    provider = DeepSeekProvider(
        client=client,
        model="deepseek-v4-flash",
        sleep=delays.append,
    )

    response = provider.complete([Message(role=MessageRole.USER, content="retry")], [])

    assert response.message.content == "ok"
    assert len(client.completions.requests) == 2
    assert delays == [0.5]


def test_provider_maps_authentication_error_without_retry_or_secret_detail() -> None:
    error = StubApiError(401, message="Bearer secret-value was rejected")
    client = RecordingClient(error)
    sink = RecordingEventSink(sensitive_values=["secret-value"])
    provider = DeepSeekProvider(
        client=client,
        model="deepseek-v4-flash",
        event_sink=sink,
    )

    with pytest.raises(ModelProviderError) as caught:
        provider.complete([Message(role=MessageRole.USER, content="hello")], [])

    assert caught.value.error_type == "authentication_error"
    assert caught.value.retryable is False
    assert caught.value.request_id == "request-test"
    assert "secret-value" not in str(caught.value)
    assert len(client.completions.requests) == 1
    assert sink.events == []


def test_provider_stops_after_three_recoverable_attempts() -> None:
    client = RecordingClient(StubApiError(503), StubApiError(503), StubApiError(503))
    delays: list[float] = []
    provider = DeepSeekProvider(
        client=client,
        model="deepseek-v4-flash",
        sleep=delays.append,
    )

    with pytest.raises(ModelProviderError) as caught:
        provider.complete([Message(role=MessageRole.USER, content="retry")], [])

    assert caught.value.error_type == "server_error"
    assert caught.value.retryable is True
    assert len(client.completions.requests) == 3
    assert delays == [0.5, 1.0]
