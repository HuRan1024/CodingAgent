from coding_agent.context.compactor import ContextCompactor
from coding_agent.models.types import AgentPhase, Message, MessageRole, ToolCall
from coding_agent.session import SessionState


def test_compactor_keeps_recent_tool_call_group_and_records_authoritative_facts() -> None:
    state = SessionState.new("/tmp/project")
    old_call = ToolCall(id="call-old", name="read_file", arguments={"path": "old.txt"})
    recent_call = ToolCall(id="call-new", name="write_file", arguments={"path": "index.html"})
    state.messages.extend(
        [
            Message(role=MessageRole.USER, content="创建 2048 网页游戏"),
            Message(role=MessageRole.ASSISTANT, content=None, tool_calls=[old_call]),
            Message(role=MessageRole.TOOL, content="old result", tool_call_id=old_call.id),
            Message(role=MessageRole.ASSISTANT, content=None, tool_calls=[recent_call]),
            Message(role=MessageRole.TOOL, content="new result", tool_call_id=recent_call.id),
        ]
    )
    state.active_task_start_index = 0
    state.phase = AgentPhase.EXECUTING

    checkpoint = ContextCompactor(keep_recent_groups=1).compact(
        state,
        files_changed=["index.html"],
        verification_commands=["pytest -q"],
        verification_results=["3 passed"],
        completed_tool_call_ids=["call-old", "call-new"],
        semantic={
            "design_decisions": ["使用原生 JavaScript"],
            "pending_items": ["补充胜负判断"],
            "next_action": "验证移动逻辑",
        },
    )

    assert checkpoint.compacted_through_message_index == 3
    assert checkpoint.files_changed == ["index.html"]
    assert checkpoint.authoritative_facts
    assert checkpoint.design_decisions == ["使用原生 JavaScript"]
    assert checkpoint.next_action == "验证移动逻辑"
    assert state.messages[3].tool_calls[0].id == "call-new"


def test_compactor_rejects_untrusted_semantic_fact_fields() -> None:
    state = SessionState.new("/tmp/project")
    state.messages.append(Message(role=MessageRole.USER, content="继续任务"))
    state.active_task_start_index = 0

    checkpoint = ContextCompactor().compact(
        state,
        semantic={
            "files_changed": ["forged.py"],
            "design_decisions": ["保留现有接口"],
        },
    )

    assert checkpoint.files_changed == []
    assert checkpoint.design_decisions == ["保留现有接口"]
