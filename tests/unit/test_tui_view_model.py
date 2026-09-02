from __future__ import annotations

import json
from uuid import uuid4

from coding_agent.interaction.types import InteractionKind, InteractionRequest
from coding_agent.models.streaming import reasoning_delta, text_delta
from coding_agent.models.types import Message, MessageRole, ToolCall
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolResult
from coding_agent.ui.tui.view_model import (
    TimelineKind,
    ToolActivityGroup,
    WorkbenchState,
    append_user_message,
    reduce_event,
    toggle_tool,
    with_interaction,
    workbench_from_session,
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


def test_live_ask_user_prompt_completes_assistant_text_after_colon() -> None:
    state = reduce_event(
        WorkbenchState(),
        _event(
            EventKind.MODEL_STREAM_EVENT,
            text_delta("好的，再确认一下功能范围：").to_dict(),
        ),
    )
    state = reduce_event(
        state,
        _event(EventKind.MODEL_CALL_COMPLETED, {"finish_reason": "tool_calls"}),
    )

    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_STARTED,
            {
                "call_id": "ask-1",
                "tool_name": "ask_user",
                "summary": "询问用户",
                "interaction_prompt": "你希望包含哪些功能？",
            },
        ),
    )

    assert len(state.timeline) == 1
    assert state.timeline[0].kind is TimelineKind.ASSISTANT
    assert state.timeline[0].body == ("好的，再确认一下功能范围：\n\n你希望包含哪些功能？")


def test_successful_finish_task_completes_assistant_summary_after_colon() -> None:
    state = reduce_event(
        WorkbenchState(),
        _event(EventKind.MODEL_STREAM_EVENT, text_delta("任务总结：").to_dict()),
    )
    state = reduce_event(
        state,
        _event(EventKind.MODEL_CALL_COMPLETED, {"finish_reason": "tool_calls"}),
    )

    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_COMPLETED,
            {
                "call_id": "finish-1",
                "tool_name": "finish_task",
                "success": True,
                "error": None,
                "metadata": {},
                "result": {
                    "data": {
                        "summary": "已完成网页游戏。",
                        "verification": "定向测试通过。",
                        "limitations": "未运行全量测试。",
                    },
                    "metadata": {},
                },
            },
        ),
    )

    assert state.timeline[0].body == (
        "任务总结：\n\n已完成网页游戏。\n\n验证：定向测试通过。\n限制：未运行全量测试。"
    )


def test_failed_finish_task_does_not_display_unaccepted_summary() -> None:
    state = reduce_event(
        WorkbenchState(),
        _event(EventKind.MODEL_STREAM_EVENT, text_delta("任务总结：").to_dict()),
    )
    state = reduce_event(
        state,
        _event(EventKind.MODEL_CALL_COMPLETED, {"finish_reason": "tool_calls"}),
    )

    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_COMPLETED,
            {
                "call_id": "finish-1",
                "tool_name": "finish_task",
                "success": False,
                "error": {"type": "completion_rejected"},
                "metadata": {},
                "result": {
                    "data": {
                        "summary": "不应显示的完成声明。",
                        "verification": "无。",
                        "limitations": "无。",
                    },
                    "metadata": {},
                },
            },
        ),
    )

    assert state.timeline[0].body == "任务总结："


def test_adjacent_tools_group_by_model_round_and_control_tools_stay_hidden() -> None:
    state = reduce_event(
        WorkbenchState(),
        _event(EventKind.MODEL_CALL_COMPLETED, {"finish_reason": "tool_calls"}),
    )
    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_STARTED,
            {
                "call_id": "call-1",
                "tool_name": "read_file",
                "summary": "读取 src/app.py",
            },
        ),
    )
    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_STARTED,
            {
                "call_id": "call-2",
                "tool_name": "search_text",
                "summary": "在 src 中搜索",
            },
        ),
    )
    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_STARTED,
            {"call_id": "plan-1", "tool_name": "update_plan", "summary": "更新计划"},
        ),
    )

    assert len(state.timeline) == 1
    group = state.timeline[0]
    assert isinstance(group, ToolActivityGroup)
    assert [item.summary for item in group.items] == ["读取 src/app.py", "在 src 中搜索"]
    assert group.status == "running"
    assert group.expanded is False

    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_COMPLETED,
            {
                "call_id": "call-1",
                "tool_name": "read_file",
                "success": True,
                "error": None,
                "metadata": {"duration_ms": 12},
                "result": {
                    "data": {"content": "not displayed"},
                    "metadata": {"duration_ms": 12},
                },
            },
        ),
    )
    assert len(state.timeline) == 1
    group = state.timeline[0]
    assert isinstance(group, ToolActivityGroup)
    assert group.items[0].status == "succeeded"
    assert "12ms" in group.items[0].details
    assert "not displayed" not in group.items[0].details

    toggled = toggle_tool(state, "call-1")
    toggled_group = toggled.timeline[0]
    assert isinstance(toggled_group, ToolActivityGroup)
    assert toggled_group.expanded is True
    assert isinstance(state.timeline[0], ToolActivityGroup)
    assert state.timeline[0].expanded is False

    state = reduce_event(
        state,
        _event(EventKind.MODEL_CALL_COMPLETED, {"finish_reason": "tool_calls"}),
    )
    state = reduce_event(
        state,
        _event(
            EventKind.TOOL_CALL_STARTED,
            {
                "call_id": "call-3",
                "tool_name": "run_command",
                "summary": "运行命令",
                "invocation": "$ python -m pytest focused.py -q",
            },
        ),
    )
    assert len(state.timeline) == 2
    command_group = state.timeline[-1]
    assert isinstance(command_group, ToolActivityGroup)
    assert "$ python -m pytest focused.py -q" in command_group.details


def test_workbench_from_session_restores_messages_and_compact_tool_activity(tmp_path) -> None:
    session = SessionState.new(tmp_path)
    session.messages.extend(
        [
            Message(role=MessageRole.USER, content="检查项目"),
            Message(
                role=MessageRole.ASSISTANT,
                content=None,
                tool_calls=[
                    ToolCall(
                        id="read-1",
                        name="read_file",
                        arguments={"path": "src/app.py"},
                    ),
                    ToolCall(
                        id="command-1",
                        name="run_command",
                        arguments={"command": "python -m pytest focused.py -q"},
                    ),
                    ToolCall(id="plan-1", name="update_plan", arguments={"items": []}),
                ],
            ),
            Message(
                role=MessageRole.TOOL,
                tool_call_id="read-1",
                content=json.dumps(
                    ToolResult(
                        call_id="read-1",
                        tool_name="read_file",
                        success=True,
                        data={"content": "hidden file contents"},
                        metadata={"duration_ms": 8},
                    ).to_dict()
                ),
            ),
            Message(
                role=MessageRole.TOOL,
                tool_call_id="command-1",
                content=json.dumps(
                    ToolResult(
                        call_id="command-1",
                        tool_name="run_command",
                        success=True,
                        data={"exit_code": 0, "stdout": "1 passed", "stderr": ""},
                    ).to_dict()
                ),
            ),
            Message(
                role=MessageRole.TOOL,
                tool_call_id="plan-1",
                content=json.dumps(
                    ToolResult(
                        call_id="plan-1",
                        tool_name="update_plan",
                        success=True,
                        data={"items": []},
                    ).to_dict()
                ),
            ),
            Message(role=MessageRole.ASSISTANT, content="# 已完成"),
        ]
    )

    state = workbench_from_session(session)

    assert len(state.timeline) == 3
    assert state.timeline[0].kind is TimelineKind.USER
    assert isinstance(state.timeline[1], ToolActivityGroup)
    assert len(state.timeline[1].items) == 2
    assert state.timeline[1].items[0].summary == "读取 src/app.py"
    assert state.timeline[1].items[0].status == "succeeded"
    assert "hidden file contents" not in state.timeline[1].items[0].details
    assert "$ python -m pytest focused.py -q" in state.timeline[1].details
    assert state.timeline[2].kind is TimelineKind.ASSISTANT
    assert state.timeline[2].body == "# 已完成"


def test_workbench_from_session_restores_ask_user_prompt_after_assistant_colon(
    tmp_path,
) -> None:
    session = SessionState.new(tmp_path)
    session.messages.append(
        Message(
            role=MessageRole.ASSISTANT,
            content="好的，再确认一下功能范围：",
            tool_calls=[
                ToolCall(
                    id="ask-1",
                    name="ask_user",
                    arguments={
                        "question": "你希望包含哪些功能？",
                        "options": ["基础版", "完整版"],
                    },
                )
            ],
        )
    )

    state = workbench_from_session(session)

    assert len(state.timeline) == 1
    assert state.timeline[0].kind is TimelineKind.ASSISTANT
    assert state.timeline[0].body == ("好的，再确认一下功能范围：\n\n你希望包含哪些功能？")


def test_workbench_from_session_restores_successful_finish_task_summary(
    tmp_path,
) -> None:
    session = SessionState.new(tmp_path)
    session.messages.extend(
        [
            Message(
                role=MessageRole.ASSISTANT,
                content="任务总结：",
                tool_calls=[
                    ToolCall(
                        id="finish-1",
                        name="finish_task",
                        arguments={
                            "summary": "已完成网页游戏。",
                            "verification": "定向测试通过。",
                            "limitations": "未运行全量测试。",
                        },
                    )
                ],
            ),
            Message(
                role=MessageRole.TOOL,
                tool_call_id="finish-1",
                content=json.dumps(
                    ToolResult(
                        call_id="finish-1",
                        tool_name="finish_task",
                        success=True,
                        data={
                            "summary": "已完成网页游戏。",
                            "verification": "定向测试通过。",
                            "limitations": "未运行全量测试。",
                        },
                    ).to_dict()
                ),
            ),
        ]
    )

    state = workbench_from_session(session)

    assert state.timeline[0].body == (
        "任务总结：\n\n已完成网页游戏。\n\n验证：定向测试通过。\n限制：未运行全量测试。"
    )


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
    assert state.timeline[-1].body == "模型请求失败（connection_error）。"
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
