import json

import pytest

from coding_agent.context.manager import CODING_AGENT_SYSTEM_PROMPT, ConversationManager
from coding_agent.models.types import Message, MessageRole, PlanItem, PlanStatus, ToolCall
from coding_agent.session import SessionState, TaskSummary


def _state_with_current_task() -> SessionState:
    state = SessionState.new("/tmp/project")
    state.messages.extend(
        [
            Message(role=MessageRole.SYSTEM, content="system constraints"),
            Message(role=MessageRole.USER, content="previous request"),
            Message(
                role=MessageRole.ASSISTANT,
                content="old verbose detail " * 30,
            ),
            Message(role=MessageRole.USER, content="current request"),
            Message(role=MessageRole.ASSISTANT, content="recent observation"),
        ]
    )
    state.active_task_start_index = 3
    state.task_summaries.append(
        TaskSummary(
            user_request="previous request",
            result="previous result",
            files_changed=[],
            verification_commands=[],
            verification_results=["previous verification"],
            limitations=[],
        )
    )
    state.current_plan.append(
        PlanItem(
            id="step-1",
            description="Inspect the current project",
            status=PlanStatus.IN_PROGRESS,
            verification="Run focused tests",
        )
    )
    failed_call = ToolCall(id="call-failed", name="read_file", arguments={"path": "x"})
    state.messages.extend(
        [
            Message(role=MessageRole.ASSISTANT, content=None, tool_calls=[failed_call]),
            Message(
                role=MessageRole.TOOL,
                content=('{"success":false,"error":{"message":"latest-error"}}'),
                tool_call_id=failed_call.id,
            ),
        ]
    )
    return state


def test_context_keeps_mandatory_and_recent_content_without_old_raw_task() -> None:
    state = _state_with_current_task()
    original = state.to_dict()
    manager = ConversationManager(
        max_context_chars=1_200,
        target_ratio=0.75,
        max_tool_message_chars=160,
    )

    context = manager.build_context(state)
    text = "\n".join(message.content or "" for message in context)

    assert "system constraints" in text
    assert "current request" in text
    assert "step-1" in text
    assert "latest-error" in text
    assert "recent observation" in text
    assert "previous result" in text
    assert "old verbose detail" not in text
    assert state.to_dict() == {
        **original,
        "context_statistics": state.context_statistics,
    }


def test_context_selects_assistant_tool_call_and_results_as_one_group() -> None:
    state = SessionState.new("/tmp/project")
    call = ToolCall(id="call-1", name="read_file", arguments={"path": "README.md"})
    state.messages.extend(
        [
            Message(role=MessageRole.USER, content="current task"),
            Message(
                role=MessageRole.ASSISTANT,
                content=None,
                reasoning_content="R" * 200,
                tool_calls=[call],
            ),
            Message(
                role=MessageRole.TOOL,
                content='{"success":true,"data":{"text":"contents"}}',
                tool_call_id=call.id,
            ),
        ]
    )
    state.active_task_start_index = 0

    included = ConversationManager(max_context_chars=600).build_context(state)
    omitted = ConversationManager(max_context_chars=180).build_context(state)

    assert [message.role for message in included] == [
        MessageRole.USER,
        MessageRole.ASSISTANT,
        MessageRole.TOOL,
    ]
    assert [message.role for message in omitted] == [MessageRole.USER]
    assert included[1].reasoning_content == "R" * 200


def test_context_truncates_tool_copy_with_head_tail_metadata() -> None:
    state = SessionState.new("/tmp/project")
    original_content = "A" * 120 + "Z" * 120
    call = ToolCall(id="call-1", name="read_file", arguments={"path": "large.txt"})
    state.messages.extend(
        [
            Message(role=MessageRole.USER, content="inspect large file"),
            Message(role=MessageRole.ASSISTANT, content=None, tool_calls=[call]),
            Message(
                role=MessageRole.TOOL,
                content=original_content,
                tool_call_id=call.id,
            ),
        ]
    )
    state.active_task_start_index = 0

    context = ConversationManager(
        max_context_chars=1_000,
        max_tool_message_chars=60,
    ).build_context(state)
    tool_message = next(message for message in context if message.role is MessageRole.TOOL)
    payload = json.loads(tool_message.content or "")

    assert payload["truncated"] is True
    assert payload["original_chars"] == 240
    assert payload["head"].startswith("A")
    assert payload["tail"].endswith("Z")
    assert state.messages[-1].content == original_content
    assert state.context_statistics["truncated_tool_messages"] == 1


def test_context_marks_exhausted_when_mandatory_content_exceeds_budget() -> None:
    state = SessionState.new("/tmp/project")
    state.messages.extend(
        [
            Message(role=MessageRole.SYSTEM, content="S" * 80),
            Message(role=MessageRole.USER, content="U" * 80),
        ]
    )
    state.active_task_start_index = 1

    context = ConversationManager(max_context_chars=100).build_context(state)

    assert len(context) == 2
    assert state.context_statistics["exhausted"] is True
    assert state.context_statistics["estimated_chars"] > 100


def test_context_build_is_deterministic() -> None:
    state = _state_with_current_task()
    manager = ConversationManager(max_context_chars=800, max_tool_message_chars=120)

    first = [message.to_dict() for message in manager.build_context(state)]
    second = [message.to_dict() for message in manager.build_context(state)]

    assert second == first


def test_configured_system_prompt_precedes_task_without_mutating_session() -> None:
    state = SessionState.new("/tmp/project")
    state.messages.append(Message(role=MessageRole.USER, content="repair the project"))
    state.active_task_start_index = 0
    original_messages = [message.to_dict() for message in state.messages]

    context = ConversationManager(system_prompt=CODING_AGENT_SYSTEM_PROMPT).build_context(state)

    assert context[0] == Message(
        role=MessageRole.SYSTEM,
        content=CODING_AGENT_SYSTEM_PROMPT,
    )
    assert "submit_plan" in (context[0].content or "")
    assert "finish_task" in (context[0].content or "")
    assert "pending -> in_progress -> completed" in (context[0].content or "")
    assert "at most one in_progress" in (context[0].content or "")
    assert "New items may start as pending, in_progress, or blocked" in (context[0].content or "")
    prompt = (context[0].content or "").lower()
    assert "blocked item must return to pending or in_progress before completed" in prompt
    assert "completed item may stay completed or reopen as in_progress" in prompt
    assert "Do not add a meta plan item" in (context[0].content or "")
    assert [message.to_dict() for message in state.messages] == original_messages


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_context_chars": 0},
        {"max_context_chars": True},
        {"target_ratio": 0.0},
        {"target_ratio": 1.0},
        {"target_ratio": float("inf")},
        {"max_tool_message_chars": 0},
    ],
)
def test_context_manager_rejects_invalid_limits(kwargs: dict[str, object]) -> None:
    with pytest.raises((TypeError, ValueError)):
        ConversationManager(**kwargs)  # type: ignore[arg-type]
