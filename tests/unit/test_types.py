import json
from uuid import UUID

import pytest

from coding_agent.models.types import (
    AgentPhase,
    Message,
    MessageRole,
    ModelResponse,
    PlanItem,
    PlanStatus,
    ToolCall,
    UsageInfo,
)
from coding_agent.session import ActiveTaskCheckpoint, SessionState, TaskSummary
from coding_agent.tools.base import ToolError, ToolResult


def _state_with_nested_values() -> SessionState:
    call = ToolCall(id="call-1", name="read_file", arguments={"path": "README.md"})
    state = SessionState.new("/tmp/project")
    state.messages.extend(
        [
            Message(role=MessageRole.USER, content="inspect the project"),
            Message(role=MessageRole.ASSISTANT, content=None, tool_calls=[call]),
            Message(role=MessageRole.TOOL, content='{"text": "hello"}', tool_call_id=call.id),
        ]
    )
    state.task_summaries.append(
        TaskSummary(
            user_request="inspect the project",
            result="inspection completed",
            files_changed=[],
            verification_commands=["read_file README.md"],
            verification_results=["README.md was readable"],
            limitations=[],
        )
    )
    state.current_plan.append(
        PlanItem(
            id="step-1",
            description="Read the project",
            status=PlanStatus.IN_PROGRESS,
            verification="Record the file contents",
        )
    )
    state.phase = AgentPhase.EXECUTING
    state.iteration_count = 2
    state.consecutive_error_count = 1
    state.context_statistics["estimated_characters"] = 128
    state.active_task_start_index = 1
    return state


def test_session_state_round_trip_preserves_nested_domain_objects() -> None:
    state = _state_with_nested_values()

    restored = SessionState.from_dict(state.to_dict())

    assert restored == state


def test_task_summary_round_trip_isolates_mutable_lists() -> None:
    summary = TaskSummary(
        user_request="fix parser",
        result="tests passed",
        files_changed=["src/parser.py"],
        verification_commands=["pytest tests/test_parser.py -q"],
        verification_results=["3 passed"],
        limitations=["coverage not run"],
    )

    payload = summary.to_dict()
    restored = TaskSummary.from_dict(payload)
    payload["files_changed"].append("unexpected.py")  # type: ignore[union-attr]

    assert restored == summary
    assert restored.files_changed == ["src/parser.py"]


def test_session_round_trip_preserves_active_task_boundary() -> None:
    state = SessionState.new("/tmp/project")
    state.messages.extend(
        [
            Message(role=MessageRole.SYSTEM, content="system constraints"),
            Message(role=MessageRole.USER, content="current task"),
        ]
    )
    state.active_task_start_index = 1

    restored = SessionState.from_dict(state.to_dict())

    assert restored.active_task_start_index == 1


def test_active_task_checkpoint_round_trip_preserves_authoritative_and_semantic_fields() -> None:
    checkpoint = ActiveTaskCheckpoint(
        original_request="创建 2048 网页游戏",
        phase=AgentPhase.EXECUTING,
        plan=[
            PlanItem(
                id="step-1",
                description="实现游戏逻辑",
                status=PlanStatus.IN_PROGRESS,
                verification="运行浏览器测试",
            )
        ],
        plan_signature="sha256:approved",
        execution_cycle=2,
        cycle_iteration=17,
        cumulative_iterations=77,
        compacted_through_message_index=42,
        compaction_count=1,
        files_changed=["index.html"],
        verification_commands=["pytest -q"],
        verification_results=["3 passed"],
        recent_errors=["首次测试失败"],
        completed_tool_call_ids=["call-1"],
        authoritative_facts=["index.html 已由 write_file 成功写入"],
        design_decisions=["使用原生 HTML/CSS/JavaScript"],
        pending_items=["补充胜负判断"],
        next_action="实现键盘控制",
    )

    restored = ActiveTaskCheckpoint.from_dict(checkpoint.to_dict())

    assert restored == checkpoint
    assert restored.plan[0].status is PlanStatus.IN_PROGRESS


def test_session_loads_legacy_payload_without_active_checkpoint_fields() -> None:
    payload = SessionState.new("/tmp/project").to_dict()
    payload.pop("active_checkpoint")
    payload.pop("execution_cycle")
    payload.pop("cumulative_iteration_count")

    restored = SessionState.from_dict(payload)

    assert restored.active_checkpoint is None
    assert restored.execution_cycle == 1
    assert restored.cumulative_iteration_count == 0


@pytest.mark.parametrize("value", [-1, 2, 1.5, "1"])
def test_session_rejects_invalid_active_task_boundary(value: object) -> None:
    with pytest.raises((TypeError, ValueError), match="active_task_start_index"):
        SessionState(
            session_id=str(UUID("12345678-1234-5678-1234-567812345678")),
            workspace_root="/tmp/project",
            messages=[Message(role=MessageRole.USER, content="task")],
            active_task_start_index=value,  # type: ignore[arg-type]
        )


def test_domain_objects_serialize_to_json() -> None:
    state = _state_with_nested_values()
    response = ModelResponse(
        message=Message(role=MessageRole.ASSISTANT, content="done"),
        finish_reason="stop",
        usage=UsageInfo(prompt_tokens=10, completion_tokens=4, total_tokens=14),
    )
    result = ToolResult(
        call_id="call-1",
        tool_name="run_command",
        success=True,
        data={"exit_code": 7, "stdout": "", "stderr": "failed"},
        metadata={"duration_ms": 12, "truncated": False},
    )

    encoded = json.dumps(
        {
            "state": state.to_dict(),
            "response": response.to_dict(),
            "result": result.to_dict(),
        }
    )

    assert '"session_id"' in encoded
    assert ToolResult.from_dict(result.to_dict()) == result
    assert ModelResponse.from_dict(response.to_dict()) == response


def test_mutable_defaults_are_not_shared() -> None:
    first = SessionState.new("/tmp/first")
    second = SessionState.new("/tmp/second")

    first.messages.append(Message(role=MessageRole.USER, content="first"))
    first.current_plan.append(
        PlanItem(
            id="step-1",
            description="First step",
            status=PlanStatus.PENDING,
            verification="Run the unit test",
        )
    )
    first.context_statistics["characters"] = 10

    assert second.messages == []
    assert second.current_plan == []
    assert second.context_statistics == {}


def test_new_session_generates_unique_uuid_and_preserves_workspace() -> None:
    first = SessionState.new("/tmp/project")
    second = SessionState.new("/tmp/project")

    assert first.session_id != second.session_id
    assert str(UUID(first.session_id)) == first.session_id
    assert first.workspace_root == "/tmp/project"
    assert first.phase is AgentPhase.INITIALIZING


@pytest.mark.parametrize(
    ("factory", "match"),
    [
        (lambda: Message(role="invalid", content="hello"), "role"),
        (
            lambda: PlanItem(
                id="step-1",
                description="Read files",
                status="invalid",
                verification="Inspect output",
            ),
            "status",
        ),
        (lambda: SessionState.new("/tmp/project", phase="invalid"), "phase"),
        (
            lambda: UsageInfo(prompt_tokens=-1, completion_tokens=0, total_tokens=0),
            "prompt_tokens",
        ),
    ],
)
def test_invalid_enum_and_counter_values_are_rejected(factory, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        factory()


@pytest.mark.parametrize(
    "factory",
    [
        lambda: Message(role=MessageRole.USER, content=None),
        lambda: Message(role=MessageRole.ASSISTANT, content=None),
        lambda: Message(
            role=MessageRole.USER,
            content="hello",
            tool_calls=[ToolCall(id="1", name="read_file", arguments={})],
        ),
        lambda: Message(role=MessageRole.TOOL, content="result"),
        lambda: Message(
            role=MessageRole.USER,
            content="hello",
            tool_call_id="call-1",
        ),
    ],
)
def test_message_role_constraints_are_enforced(factory) -> None:
    with pytest.raises(ValueError):
        factory()


def test_assistant_tool_call_and_tool_result_message_are_valid() -> None:
    call = ToolCall(id="call-1", name="read_file", arguments={"path": "README.md"})

    assistant = Message(role="assistant", content=None, tool_calls=[call])
    tool = Message(role="tool", content="contents", tool_call_id=call.id)

    assert assistant.role is MessageRole.ASSISTANT
    assert assistant.tool_calls == [call]
    assert tool.role is MessageRole.TOOL


def test_assistant_reasoning_round_trip() -> None:
    message = Message(
        role=MessageRole.ASSISTANT,
        content="final",
        reasoning_content="private reasoning",
    )

    assert Message.from_dict(message.to_dict()) == message
    assert message.to_dict()["reasoning_content"] == "private reasoning"


@pytest.mark.parametrize("role", [MessageRole.SYSTEM, MessageRole.USER, MessageRole.TOOL])
def test_only_assistant_message_can_carry_reasoning_content(role: MessageRole) -> None:
    kwargs: dict[str, object] = {
        "role": role,
        "content": "content",
        "reasoning_content": "private reasoning",
    }
    if role is MessageRole.TOOL:
        kwargs["tool_call_id"] = "call-1"

    with pytest.raises(ValueError, match="reasoning_content"):
        Message(**kwargs)  # type: ignore[arg-type]


def test_message_rejects_invalid_reasoning_content() -> None:
    with pytest.raises(TypeError, match="reasoning_content"):
        Message(
            role=MessageRole.ASSISTANT,
            content="final",
            reasoning_content=object(),  # type: ignore[arg-type]
        )

    with pytest.raises(ValueError, match="reasoning_content"):
        Message(role=MessageRole.ASSISTANT, content="final", reasoning_content="  ")


@pytest.mark.parametrize(
    "factory",
    [
        lambda: ToolResult(
            call_id="call-1",
            tool_name="read_file",
            success=True,
            error=ToolError(type="unexpected", message="must not be present"),
        ),
        lambda: ToolResult(
            call_id="call-1",
            tool_name="read_file",
            success=False,
        ),
    ],
)
def test_tool_result_requires_consistent_error_state(factory) -> None:
    with pytest.raises(ValueError, match="error"):
        factory()


def test_nonzero_command_exit_can_be_a_successful_tool_observation() -> None:
    result = ToolResult(
        call_id="call-1",
        tool_name="run_command",
        success=True,
        data={"exit_code": 7},
    )

    assert result.success is True
    assert result.data == {"exit_code": 7}


@pytest.mark.parametrize(
    "payload",
    [
        {"id": "call-1", "name": "read_file"},
        {"id": "call-1", "name": "read_file", "arguments": {}, "extra": True},
        {"id": "call-1", "name": "read_file", "arguments": []},
    ],
)
def test_tool_call_from_dict_rejects_invalid_shapes(payload: dict[str, object]) -> None:
    with pytest.raises(TypeError):
        ToolCall.from_dict(payload)


def test_non_json_values_are_rejected() -> None:
    with pytest.raises(TypeError, match="JSON"):
        ToolCall(id="call-1", name="read_file", arguments={"bad": object()})

    with pytest.raises(TypeError, match="JSON"):
        ToolResult(
            call_id="call-1",
            tool_name="read_file",
            success=True,
            data=object(),
        )


def test_session_serialization_excludes_credentials_and_environment_snapshots() -> None:
    payload = SessionState.new("/tmp/project").to_dict()

    lowered_keys = {key.lower() for key in payload}
    assert "api_key" not in lowered_keys
    assert "deepseek_api_key" not in lowered_keys
    assert "environment" not in lowered_keys
    assert "env" not in lowered_keys
