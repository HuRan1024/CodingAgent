import json
import threading

import pytest

from coding_agent.cancellation import CancellationToken
from coding_agent.models.streaming import (
    ModelStreamEvent,
    ModelStreamEventKind,
    finish_event,
    reasoning_delta,
    text_delta,
    tool_delta,
    tool_start,
    usage_event,
)
from coding_agent.models.types import UsageInfo


def test_cancellation_token_is_thread_safe_and_idempotent() -> None:
    token = CancellationToken()

    assert token.cancelled is False

    threads = [threading.Thread(target=token.cancel) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert token.cancelled is True
    token.cancel()
    assert token.cancelled is True


@pytest.mark.parametrize(
    "event",
    [
        text_delta("hello"),
        reasoning_delta("because"),
        tool_start(index=0, call_id="call-1", name="read_file"),
        tool_delta(index=0, arguments_delta='{"path":"README.md"}'),
        usage_event(UsageInfo(prompt_tokens=3, completion_tokens=2, total_tokens=5)),
        finish_event("tool_calls"),
    ],
)
def test_model_stream_event_round_trip_is_json_serializable(event: ModelStreamEvent) -> None:
    payload = event.to_dict()

    json.dumps(payload)

    assert ModelStreamEvent.from_dict(payload) == event


@pytest.mark.parametrize(
    "factory",
    [
        lambda: text_delta(" "),
        lambda: reasoning_delta("\n"),
        lambda: tool_delta(index=0, arguments_delta="\t"),
    ],
)
def test_model_stream_event_preserves_whitespace_only_deltas(factory) -> None:
    event = factory()

    assert ModelStreamEvent.from_dict(event.to_dict()) == event


@pytest.mark.parametrize(
    "factory",
    [
        lambda: text_delta(""),
        lambda: reasoning_delta(""),
        lambda: tool_start(index=-1, call_id="call-1", name="read_file"),
        lambda: tool_start(index=0, call_id="", name="read_file"),
        lambda: tool_delta(index=True, arguments_delta="{}"),
        lambda: tool_delta(index=0, arguments_delta=""),
        lambda: finish_event(""),
    ],
)
def test_model_stream_event_rejects_invalid_variant_values(factory) -> None:
    with pytest.raises((TypeError, ValueError)):
        factory()


def test_model_stream_event_rejects_fields_from_another_variant() -> None:
    with pytest.raises(ValueError, match="text_delta"):
        ModelStreamEvent(
            kind=ModelStreamEventKind.TEXT_DELTA,
            delta="hello",
            finish_reason="stop",
        )


def test_model_stream_event_rejects_sdk_or_unknown_payload_fields() -> None:
    payload = text_delta("hello").to_dict()
    payload["sdk_chunk"] = object()

    with pytest.raises(TypeError, match="unknown keys"):
        ModelStreamEvent.from_dict(payload)
