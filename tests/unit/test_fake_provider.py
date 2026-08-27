import pytest

from coding_agent.models.base import ModelRequest
from coding_agent.models.fake import FakeModelExhaustedError, FakeModelProvider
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
