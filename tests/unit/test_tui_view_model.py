from __future__ import annotations

from uuid import uuid4

from coding_agent.interaction.types import InteractionKind, InteractionRequest
from coding_agent.models.streaming import reasoning_delta, text_delta
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.ui.tui.view_model import (
    TimelineKind,
    WorkbenchState,
    append_user_message,
    reduce_event,
    toggle_tool,
    with_interaction,
)


def _event(kind: EventKind, data: dict | None = None) -> AgentEvent:
    return AgentEvent.now(kind, session_id=None, data=data or {})


def test_stream_drafts_become_one_final_assistant_timeline_item() -> None:
    state = append_user_message(WorkbenchState(), "Inspect repository")

    assert state.timeline[0].kind is TimelineKind.USER
    assert state.timeline[0].body == "Inspect repository"

    state = reduce_event(
        state,
        _event(EventKind.MODEL_STREAM_EVENT, text_delta("Hello ").to_dict()),
    )
    state = reduce_event(
        state,
        _event(EventKind.MODEL_STREAM_EVENT, reasoning_delta("Inspect ").to_dict()),
    )
    state = reduce_event(
        state,
        _event(EventKind.MODEL_STREAM_EVENT, text_delta("world").to_dict()),
    )

    assert state.draft_text == "Hello world"
    assert state.draft_reasoning == "Inspect "
    assert len(state.timeline) == 1

    state = reduce_event(
        state,
        _event(EventKind.MODEL_CALL_COMPLETED, {"finish_reason": "stop"}),
    )

    assert state.draft_text == ""
    assert state.draft_reasoning == ""
    assert len(state.timeline) == 2
    assert state.timeline[1].kind is TimelineKind.ASSISTANT
    assert state.timeline[1].body == "Hello world"
    assert state.timeline[1].reasoning == "Inspect "


def test_tool_timeline_updates_in_place_and_expands_only_on_request() -> None:
    state = reduce_event(
        WorkbenchState(),
        _event(
            EventKind.TOOL_CALL_STARTED,
            {"call_id": "call-1", "tool_name": "write_file"},
        ),
    )

    assert len(state.timeline) == 1
    assert state.timeline[0].kind is TimelineKind.TOOL
    assert state.timeline[0].status == "running"
    assert state.timeline[0].expanded is False

    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_COMPLETED,
            {
                "call_id": "call-1",
                "tool_name": "write_file",
                "success": True,
                "error": None,
                "metadata": {"duration_ms": 12},
            },
        ),
    )
    assert len(state.timeline) == 1
    assert state.timeline[0].status == "succeeded"
    assert "12" in state.timeline[0].details

    toggled = toggle_tool(state, "call-1")
    assert toggled.timeline[0].expanded is True
    assert state.timeline[0].expanded is False


def test_plan_context_interaction_and_task_status_reduce_independently() -> None:
    session_id = str(uuid4())
    request = InteractionRequest.new(
        session_id=session_id,
        kind=InteractionKind.PERMISSION,
        body="Write notes.txt",
        options=["allow_once", "deny"],
    )
    state = reduce_event(WorkbenchState(), _event(EventKind.TASK_STARTED))
    state = reduce_event(
        state,
        _event(
            EventKind.PLAN_UPDATED,
            {
                "items": [
                    {
                        "id": "inspect",
                        "description": "Inspect repository",
                        "status": "in_progress",
                        "verification": "Read files",
                    }
                ]
            },
        ),
    )
    state = reduce_event(
        state,
        _event(
            EventKind.CONTEXT_BUILT,
            {"estimated_chars": 1200, "trimmed_messages": 2, "exhausted": False},
        ),
    )
    state = with_interaction(state, request)

    assert state.task_running is True
    assert state.task_status == "running"
    assert state.plan[0].description == "Inspect repository"
    assert state.plan[0].status == "in_progress"
    assert state.context["estimated_chars"] == 1200
    assert state.pending_interaction == request

    state = with_interaction(state, None)
    state = reduce_event(
        state,
        _event(
            EventKind.TASK_TERMINATED,
            {"reason": "user_cancelled", "succeeded": False, "iterations": 1},
        ),
    )
    assert state.task_running is False
    assert state.task_status == "user_cancelled"
    assert state.pending_interaction is None


def test_model_failure_discards_partial_draft_and_adds_sanitized_error() -> None:
    state = reduce_event(
        WorkbenchState(),
        _event(EventKind.MODEL_STREAM_EVENT, text_delta("partial secret").to_dict()),
    )

    state = reduce_event(
        state,
        _event(EventKind.MODEL_CALL_FAILED, {"error_type": "connection_error"}),
    )

    assert state.draft_text == ""
    assert state.draft_reasoning == ""
    assert state.timeline[-1].kind is TimelineKind.ERROR
    assert state.timeline[-1].body == "Model request failed (connection_error)."
    assert "partial secret" not in state.timeline[-1].body


def test_model_retry_discards_partial_draft_and_adds_concise_status() -> None:
    state = reduce_event(
        WorkbenchState(),
        _event(EventKind.MODEL_STREAM_EVENT, text_delta("discarded draft").to_dict()),
    )

    state = reduce_event(
        state,
        _event(
            EventKind.MODEL_RETRY,
            {
                "attempt": 1,
                "next_attempt": 2,
                "max_attempts": 2,
                "error_type": "incomplete_stream",
            },
        ),
    )

    assert state.draft_text == ""
    assert state.draft_reasoning == ""
    assert state.timeline[-1].kind is TimelineKind.STATUS
    assert state.timeline[-1].body == "Model response was incomplete; retrying (1/1)."
    assert "discarded draft" not in state.timeline[-1].body
