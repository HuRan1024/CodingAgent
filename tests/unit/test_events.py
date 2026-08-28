from io import StringIO

import pytest

from coding_agent.observability.events import (
    AgentEvent,
    ConsoleEventSink,
    EventKind,
    NullEventSink,
    RecordingEventSink,
    emit_safely,
)


def _event(data: dict[str, object]) -> AgentEvent:
    return AgentEvent(
        kind=EventKind.MODEL_CALL_COMPLETED,
        timestamp="2026-08-28T00:00:00+00:00",
        session_id="session-1",
        data=data,  # type: ignore[arg-type]
    )


def test_recording_sink_recursively_redacts_credentials_and_marked_values() -> None:
    event = _event(
        {
            "Authorization": "Bearer hidden",
            "config": {
                "api_key": "hidden",
                "access-token": "hidden",
                "total_tokens": 7,
            },
            "items": [{"password": "hidden"}, "prefix marked-secret suffix"],
        }
    )
    sink = RecordingEventSink(sensitive_values=["marked-secret"])

    sink.emit(event)

    assert sink.events[0]["data"] == {
        "Authorization": "[REDACTED]",
        "config": {
            "api_key": "[REDACTED]",
            "access-token": "[REDACTED]",
            "total_tokens": 7,
        },
        "items": [
            {"password": "[REDACTED]"},
            "prefix [REDACTED] suffix",
        ],
    }


def test_recording_sink_copies_event_data_before_storage() -> None:
    data = {"nested": {"value": "original"}}
    sink = RecordingEventSink()

    sink.emit(_event(data))
    data["nested"]["value"] = "changed"  # type: ignore[index]

    assert sink.events[0]["data"] == {"nested": {"value": "original"}}


def test_console_sink_writes_one_sanitized_compact_line() -> None:
    stream = StringIO()
    sink = ConsoleEventSink(stream, sensitive_values=["marked-secret"])

    sink.emit(_event({"message": "marked-secret", "api_key": "hidden"}))

    output = stream.getvalue()
    assert output.count("\n") == 1
    assert output.startswith("[model_call_completed] ")
    assert "marked-secret" not in output
    assert "hidden" not in output
    assert "[REDACTED]" in output


def test_emit_safely_does_not_propagate_sink_failure() -> None:
    class RaisingSink:
        def emit(self, event: AgentEvent) -> None:
            raise RuntimeError("sink failed")

    emit_safely(RaisingSink(), _event({"value": 1}))


def test_null_sink_accepts_events() -> None:
    NullEventSink().emit(_event({"value": 1}))


@pytest.mark.parametrize(
    "factory",
    [
        lambda: AgentEvent(
            kind="invalid",
            timestamp="2026-08-28T00:00:00+00:00",
            session_id=None,
            data={},
        ),
        lambda: AgentEvent(
            kind=EventKind.TASK_STARTED,
            timestamp="",
            session_id=None,
            data={},
        ),
        lambda: AgentEvent(
            kind=EventKind.TASK_STARTED,
            timestamp="2026-08-28T00:00:00+00:00",
            session_id="",
            data={},
        ),
        lambda: AgentEvent(
            kind=EventKind.TASK_STARTED,
            timestamp="2026-08-28T00:00:00+00:00",
            session_id=None,
            data={"bad": object()},
        ),
        lambda: RecordingEventSink(sensitive_values=[""]),
    ],
)
def test_events_reject_invalid_values(factory) -> None:
    with pytest.raises((TypeError, ValueError)):
        factory()
