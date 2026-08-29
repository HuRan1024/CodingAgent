import pytest

from coding_agent.cancellation import CancellationToken
from coding_agent.models.base import ModelProviderError, ModelRequest
from coding_agent.models.fake import FakeModelExhaustedError, FakeModelProvider
from coding_agent.models.streaming import finish_event, text_delta, usage_event
from coding_agent.models.types import Message, MessageRole, ModelResponse, UsageInfo


def _response(content: str) -> ModelResponse:
    return ModelResponse(
        message=Message(role=MessageRole.ASSISTANT, content=content),
        finish_reason="stop",
        usage=UsageInfo(prompt_tokens=1, completion_tokens=1, total_tokens=2),
    )


def test_fake_provider_returns_responses_in_order_and_records_requests() -> None:
    first = _response("first")
    second = _response("second")
    provider = FakeModelProvider([first, second])

    assert provider.complete([], []) == first
    assert provider.complete([], []) == second
    assert provider.remaining_responses == 0
    assert provider.requests == [
        ModelRequest(messages=(), tools=()),
        ModelRequest(messages=(), tools=()),
    ]


def test_fake_provider_records_deep_request_snapshots() -> None:
    provider = FakeModelProvider([_response("done")])
    messages = [Message(role=MessageRole.USER, content="inspect")]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "echo",
                "description": "Echo a value",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]

    provider.complete(messages, tools)
    messages[0].content = "changed"
    tools[0]["function"]["name"] = "changed"

    recorded = provider.requests[0]
    assert recorded.messages[0].content == "inspect"
    assert recorded.tools[0]["function"]["name"] == "echo"


def test_fake_provider_raises_clear_error_when_queue_is_exhausted() -> None:
    provider = FakeModelProvider([])

    with pytest.raises(FakeModelExhaustedError, match="no responses"):
        provider.complete([], [])


def test_fake_provider_streams_event_sequence_and_records_request() -> None:
    events = [
        text_delta("streamed"),
        finish_event("stop"),
        usage_event(UsageInfo(prompt_tokens=2, completion_tokens=1, total_tokens=3)),
    ]
    provider = FakeModelProvider([events])

    streamed = list(provider.stream([], [], CancellationToken()))

    assert streamed == events
    assert provider.requests == [ModelRequest(messages=(), tools=())]
    assert provider.remaining_responses == 0


def test_fake_provider_complete_collects_legacy_response_through_stream() -> None:
    response = _response("legacy")
    provider = FakeModelProvider([response])

    assert provider.complete([], []) == response


def test_fake_provider_rejects_cancelled_stream_before_consuming_response() -> None:
    provider = FakeModelProvider([_response("unused")])
    token = CancellationToken()
    token.cancel()

    with pytest.raises(ModelProviderError) as caught:
        list(provider.stream([], [], token))

    assert caught.value.error_type == "cancelled"
    assert provider.remaining_responses == 1
