import pytest

from coding_agent.models.base import ModelProviderError
from coding_agent.models.streaming import (
    ModelStreamAssembler,
    finish_event,
    reasoning_delta,
    text_delta,
    tool_delta,
    tool_start,
    usage_event,
)
from coding_agent.models.types import UsageInfo


def test_assembler_combines_text_reasoning_and_usage_tail() -> None:
    assembler = ModelStreamAssembler()
    assembler.accept(reasoning_delta("first "))
    assembler.accept(reasoning_delta("second"))
    assembler.accept(text_delta("hello "))
    assembler.accept(text_delta("world"))
    assembler.accept(finish_event("stop"))
    assembler.accept(usage_event(UsageInfo(prompt_tokens=5, completion_tokens=3, total_tokens=8)))

    response = assembler.finish()

    assert response.message.content == "hello world"
    assert response.message.reasoning_content == "first second"
    assert response.message.tool_calls == []
    assert response.finish_reason == "stop"
    assert response.usage == UsageInfo(prompt_tokens=5, completion_tokens=3, total_tokens=8)


def test_assembler_keeps_two_tool_argument_streams_separate() -> None:
    assembler = ModelStreamAssembler()
    assembler.accept(tool_start(index=0, call_id="a", name="read_file"))
    assembler.accept(tool_delta(index=0, arguments_delta='{"path":'))
    assembler.accept(tool_start(index=1, call_id="b", name="search_text"))
    assembler.accept(tool_delta(index=1, arguments_delta='{"query":"x"}'))
    assembler.accept(tool_delta(index=0, arguments_delta='"README.md"}'))
    assembler.accept(finish_event("tool_calls"))

    response = assembler.finish()

    assert [call.to_dict() for call in response.message.tool_calls] == [
        {"id": "a", "name": "read_file", "arguments": {"path": "README.md"}},
        {"id": "b", "name": "search_text", "arguments": {"query": "x"}},
    ]


@pytest.mark.parametrize(
    "events",
    [
        [finish_event("stop"), finish_event("stop")],
        [finish_event("stop"), text_delta("late")],
        [tool_delta(index=0, arguments_delta="{}"), finish_event("tool_calls")],
        [
            tool_start(index=0, call_id="a", name="read_file"),
            tool_delta(index=0, arguments_delta="not-json"),
            finish_event("tool_calls"),
        ],
        [
            tool_start(index=1, call_id="b", name="read_file"),
            tool_delta(index=1, arguments_delta="{}"),
            finish_event("tool_calls"),
        ],
    ],
)
def test_assembler_rejects_invalid_streams(events) -> None:
    assembler = ModelStreamAssembler()

    with pytest.raises(ModelProviderError) as caught:
        for event in events:
            assembler.accept(event)
        assembler.finish()

    assert caught.value.error_type == "invalid_response"
    assert caught.value.retryable is False


@pytest.mark.parametrize(
    "events",
    [
        [],
        [usage_event(UsageInfo(prompt_tokens=1, completion_tokens=0, total_tokens=1))],
    ],
)
def test_assembler_reports_retryable_incomplete_stream_when_finish_is_missing(events) -> None:
    assembler = ModelStreamAssembler()
    for event in events:
        assembler.accept(event)

    with pytest.raises(ModelProviderError) as caught:
        assembler.finish()

    assert caught.value.error_type == "incomplete_stream"
    assert caught.value.retryable is True


def test_assembler_rejects_duplicate_usage() -> None:
    assembler = ModelStreamAssembler()
    usage = usage_event(UsageInfo(prompt_tokens=1, completion_tokens=1, total_tokens=2))
    assembler.accept(text_delta("done"))
    assembler.accept(usage)

    with pytest.raises(ModelProviderError) as caught:
        assembler.accept(usage)

    assert caught.value.error_type == "invalid_response"


def test_cancelled_assembler_never_produces_response() -> None:
    assembler = ModelStreamAssembler()
    assembler.accept(text_delta("partial"))
    assembler.cancel()

    with pytest.raises(ModelProviderError) as caught:
        assembler.finish()

    assert caught.value.error_type == "cancelled"
    assert caught.value.retryable is False
