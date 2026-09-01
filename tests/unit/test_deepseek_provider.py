from __future__ import annotations

import sys
from collections import deque
from types import SimpleNamespace

import pytest

from coding_agent.cancellation import CancellationToken
from coding_agent.config import AgentConfig
from coding_agent.models.base import ModelProviderError
from coding_agent.models.deepseek import DeepSeekProvider
from coding_agent.models.streaming import ModelStreamEventKind
from coding_agent.models.types import Message, MessageRole, ToolCall, UsageInfo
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


def _tool_call(index: int, call_id: str, name: str, arguments: str) -> SimpleNamespace:
    return SimpleNamespace(
        index=index,
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _response(
    *,
    content: str | None,
    tool_calls: list[SimpleNamespace] | None = None,
    finish_reason: str | None = "stop",
) -> list[SimpleNamespace]:
    chunks = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=content,
                        reasoning_content=None,
                        tool_calls=tool_calls,
                    ),
                    finish_reason=None,
                )
            ],
            usage=None,
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        reasoning_content=None,
                        tool_calls=None,
                    ),
                    finish_reason=finish_reason,
                )
            ],
            usage=None,
        ),
        SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(
                prompt_tokens=11,
                completion_tokens=7,
                total_tokens=18,
            ),
        ),
    ]
    return chunks


def _reasoning_response() -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        reasoning_content="private reasoning",
                        tool_calls=None,
                    ),
                    finish_reason=None,
                )
            ],
            usage=None,
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content="answer",
                        reasoning_content=None,
                        tool_calls=None,
                    ),
                    finish_reason="stop",
                )
            ],
            usage=None,
        ),
        SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(
                prompt_tokens=4,
                completion_tokens=2,
                total_tokens=6,
            ),
        ),
    ]


class ExplodingStream:
    def __init__(self, first_chunk: SimpleNamespace, error: Exception) -> None:
        self._outcomes = iter((first_chunk, error))
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        outcome = next(self._outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def close(self) -> None:
        self.closed = True


def _content_chunk(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(
                    content=content,
                    reasoning_content=None,
                    tool_calls=None,
                ),
                finish_reason=None,
            )
        ],
        usage=None,
    )


def _reasoning_chunk(reasoning_content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(
                    content=None,
                    reasoning_content=reasoning_content,
                    tool_calls=None,
                ),
                finish_reason=None,
            )
        ],
        usage=None,
    )


def test_provider_serializes_internal_messages_and_enables_thinking_by_default() -> None:
    client = RecordingClient(_response(content="done"))
    provider = DeepSeekProvider(client=client, model="deepseek-v4-flash")
    messages = [
        Message(role=MessageRole.SYSTEM, content="system"),
        Message(role=MessageRole.USER, content="inspect"),
        Message(
            role=MessageRole.ASSISTANT,
            content=None,
            tool_calls=[ToolCall(id="call-1", name="read_file", arguments={"path": "README.md"})],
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
            "max_tokens": 32_768,
            "stream": True,
            "stream_options": {"include_usage": True},
            "extra_body": {"thinking": {"type": "enabled"}},
        }
    ]


@pytest.mark.parametrize(
    ("thinking_enabled", "expected_type"),
    [(True, "enabled"), (False, "disabled")],
)
def test_provider_from_config_uses_thinking_setting(
    monkeypatch: pytest.MonkeyPatch,
    thinking_enabled: bool,
    expected_type: str,
) -> None:
    client = RecordingClient(_response(content="done"))
    monkeypatch.setitem(
        sys.modules,
        "openai",
        SimpleNamespace(OpenAI=lambda **_kwargs: client),
    )
    provider = DeepSeekProvider.from_config(
        AgentConfig(api_key="test-only-key", thinking_enabled=thinking_enabled)
    )

    provider.complete([Message(role=MessageRole.USER, content="inspect")], [])

    assert client.completions.requests[0]["extra_body"] == {"thinking": {"type": expected_type}}


def test_provider_exposes_model_aligned_capabilities() -> None:
    provider = DeepSeekProvider(
        client=RecordingClient(_response(content="done")),
        model="deepseek-v4-flash",
    )

    capabilities = provider.capabilities

    assert capabilities.context_window_tokens == 1_048_576
    assert capabilities.max_output_tokens == 32_768
    assert capabilities.source == "model_catalog"
    assert capabilities.budget.effective_input_tokens == 895_353
    assert capabilities.budget.compact_trigger_tokens == 716_282
    assert capabilities.budget.compact_target_tokens == 447_676


def test_provider_uses_conservative_capability_for_unknown_model() -> None:
    provider = DeepSeekProvider(
        client=RecordingClient(_response(content="done")),
        model="custom-model",
    )

    assert provider.capabilities.context_window_tokens == 65_536
    assert provider.capabilities.source == "conservative_default"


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
                    _tool_call(0, "call-1", "read_file", '{"path":"README.md"}'),
                    _tool_call(1, "call-2", "run_command", '{"command":"pytest -q"}'),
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


def test_provider_accepts_tool_argument_deltas_with_null_continuation_metadata() -> None:
    chunks = _response(
        content=None,
        tool_calls=[_tool_call(0, "call-1", "read_file", '{"path"')],
        finish_reason="tool_calls",
    )
    chunks.insert(
        1,
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        reasoning_content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=None,
                                type=None,
                                function=SimpleNamespace(name=None, arguments=':"README.md"}'),
                            )
                        ],
                    ),
                    finish_reason=None,
                )
            ],
            usage=None,
        ),
    )
    provider = DeepSeekProvider(
        client=RecordingClient(chunks),
        model="deepseek-v4-flash",
    )

    response = provider.complete([Message(role=MessageRole.USER, content="inspect")], [])

    assert [call.to_dict() for call in response.message.tool_calls] == [
        {"id": "call-1", "name": "read_file", "arguments": {"path": "README.md"}}
    ]


def test_provider_preserves_whitespace_only_stream_deltas() -> None:
    chunks = _response(
        content="hello",
        tool_calls=[_tool_call(0, "call-1", "read_file", '{"path":')],
        finish_reason="tool_calls",
    )
    chunks.insert(1, _content_chunk(" "))
    chunks.insert(2, _content_chunk("world"))
    chunks.insert(3, _reasoning_chunk("think"))
    chunks.insert(4, _reasoning_chunk(" "))
    chunks.insert(5, _reasoning_chunk("through"))
    chunks.insert(
        6,
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        reasoning_content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=None,
                                type=None,
                                function=SimpleNamespace(name=None, arguments=" "),
                            )
                        ],
                    ),
                    finish_reason=None,
                )
            ],
            usage=None,
        ),
    )
    chunks.insert(
        7,
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        reasoning_content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=None,
                                type=None,
                                function=SimpleNamespace(name=None, arguments='"README.md"}'),
                            )
                        ],
                    ),
                    finish_reason=None,
                )
            ],
            usage=None,
        ),
    )
    provider = DeepSeekProvider(client=RecordingClient(chunks), model="deepseek-v4-flash")

    response = provider.complete([Message(role=MessageRole.USER, content="inspect")], [])

    assert response.message.content == "hello world"
    assert response.message.reasoning_content == "think through"
    assert [call.to_dict() for call in response.message.tool_calls] == [
        {"id": "call-1", "name": "read_file", "arguments": {"path": "README.md"}}
    ]


@pytest.mark.parametrize("arguments", ["not-json", "[]", "null"])
def test_provider_rejects_tool_arguments_that_are_not_json_objects(arguments: str) -> None:
    provider = DeepSeekProvider(
        client=RecordingClient(
            _response(
                content=None,
                tool_calls=[_tool_call(0, "call-1", "read_file", arguments)],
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


def test_provider_streams_reasoning_text_finish_and_usage() -> None:
    provider = DeepSeekProvider(
        client=RecordingClient(_reasoning_response()),
        model="deepseek-v4-flash",
    )

    events = list(
        provider.stream(
            [Message(role=MessageRole.USER, content="think")],
            [],
            CancellationToken(),
        )
    )

    assert [event.kind for event in events] == [
        ModelStreamEventKind.REASONING_DELTA,
        ModelStreamEventKind.TEXT_DELTA,
        ModelStreamEventKind.FINISH,
        ModelStreamEventKind.USAGE,
    ]
    assert events[0].delta == "private reasoning"
    assert events[1].delta == "answer"
    assert events[-1].usage == UsageInfo(prompt_tokens=4, completion_tokens=2, total_tokens=6)


def test_provider_replays_reasoning_and_can_enable_thinking() -> None:
    client = RecordingClient(_response(content="done"))
    provider = DeepSeekProvider(
        client=client,
        model="deepseek-v4-flash",
        thinking_enabled=True,
    )
    assistant = Message(
        role=MessageRole.ASSISTANT,
        content=None,
        reasoning_content="reasoning to replay",
        tool_calls=[ToolCall(id="call-1", name="read_file", arguments={"path": "README.md"})],
    )

    provider.complete([assistant], [])

    request = client.completions.requests[0]
    assert request["extra_body"] == {"thinking": {"type": "enabled"}}
    assert request["messages"][0]["reasoning_content"] == "reasoning to replay"


def test_provider_does_not_retry_failure_after_valid_delta() -> None:
    stream = ExplodingStream(_content_chunk("partial"), StubApiError(503))
    client = RecordingClient(stream, _response(content="must-not-run"))
    delays: list[float] = []
    provider = DeepSeekProvider(
        client=client,
        model="deepseek-v4-flash",
        sleep=delays.append,
    )

    with pytest.raises(ModelProviderError) as caught:
        list(provider.stream([], [], CancellationToken()))

    assert caught.value.error_type == "server_error"
    assert len(client.completions.requests) == 1
    assert delays == []


def test_provider_closes_stream_when_cancelled() -> None:
    stream = ExplodingStream(_content_chunk("partial"), _content_chunk("unused"))
    provider = DeepSeekProvider(
        client=RecordingClient(stream),
        model="deepseek-v4-flash",
    )
    token = CancellationToken()
    events = provider.stream([], [], token)

    assert next(events).delta == "partial"
    token.cancel()
    with pytest.raises(ModelProviderError) as caught:
        next(events)

    assert caught.value.error_type == "cancelled"
    assert stream.closed is True
