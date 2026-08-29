from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

from coding_agent.agent.controller import AgentController
from coding_agent.agent.termination import TerminationReason
from coding_agent.models.fake import FakeModelProvider
from coding_agent.models.types import (
    AgentPhase,
    Message,
    MessageRole,
    ModelResponse,
    ToolCall,
    UsageInfo,
)
from coding_agent.session import SessionState
from coding_agent.tools.registry import create_default_runtime


def _tool_response(call: ToolCall) -> ModelResponse:
    return ModelResponse(
        message=Message(
            role=MessageRole.ASSISTANT,
            content=None,
            tool_calls=[call],
        ),
        finish_reason="tool_calls",
        usage=UsageInfo(),
    )


def _plan_call(status: str, *, call_id: str) -> ToolCall:
    return ToolCall(
        id=call_id,
        name="update_plan",
        arguments={
            "items": [
                {
                    "id": "fix-clamp",
                    "description": "Fix clamp boundaries",
                    "status": status,
                    "verification": "Run the project test suite",
                }
            ]
        },
    )


def _write_project(workspace: Path) -> None:
    source = workspace / "src"
    source.mkdir()
    (source / "__init__.py").write_text("", encoding="utf-8")
    (source / "calculator.py").write_text(
        "def clamp(value: int) -> int:\n    return value\n",
        encoding="utf-8",
    )
    (workspace / "test_calculator.py").write_text(
        "from src.calculator import clamp\n\n\n"
        "def test_clamp_stays_between_zero_and_ten() -> None:\n"
        "    assert clamp(-1) == 0\n"
        "    assert clamp(5) == 5\n"
        "    assert clamp(11) == 10\n",
        encoding="utf-8",
    )


def test_fake_model_recovers_after_failed_verification(tmp_path: Path) -> None:
    _write_project(tmp_path)
    verification_command = f"{shlex.quote(sys.executable)} -m pytest -q"
    responses = [
        _tool_response(_plan_call("in_progress", call_id="plan-start")),
        _tool_response(
            ToolCall(
                id="read-source",
                name="read_file",
                arguments={"path": "src/calculator.py"},
            )
        ),
        _tool_response(
            ToolCall(
                id="first-fix",
                name="replace_text",
                arguments={
                    "path": "src/calculator.py",
                    "old_text": "return value",
                    "new_text": "return max(0, value)",
                },
            )
        ),
        _tool_response(
            ToolCall(
                id="failed-check",
                name="run_command",
                arguments={"command": verification_command},
            )
        ),
        _tool_response(
            ToolCall(
                id="second-fix",
                name="replace_text",
                arguments={
                    "path": "src/calculator.py",
                    "old_text": "return max(0, value)",
                    "new_text": "return min(10, max(0, value))",
                },
            )
        ),
        _tool_response(
            ToolCall(
                id="passing-check",
                name="run_command",
                arguments={"command": verification_command},
            )
        ),
        _tool_response(_plan_call("completed", call_id="plan-complete")),
        _tool_response(
            ToolCall(
                id="finish",
                name="finish_task",
                arguments={
                    "summary": "Fixed both clamp boundaries",
                    "verification": "Project test suite passed after one failed attempt",
                    "limitations": "Only the isolated project was tested",
                },
            )
        ),
    ]
    provider = FakeModelProvider(responses)
    state = SessionState.new(tmp_path)
    controller = AgentController(
        provider=provider,
        runtime=create_default_runtime(tmp_path),
        state=state,
    )

    report = controller.run_task("Make clamp keep values between zero and ten")

    assert report.stop_reason is TerminationReason.SUCCESS
    assert report.succeeded is True
    assert report.iterations == 8
    assert state.phase is AgentPhase.COMPLETED
    assert state.current_plan[0].status.value == "completed"
    assert provider.remaining_responses == 0
    assert (tmp_path / "src/calculator.py").read_text(encoding="utf-8") == (
        "def clamp(value: int) -> int:\n    return min(10, max(0, value))\n"
    )

    summary = state.task_summaries[-1]
    assert summary.files_changed == ["src/calculator.py"]
    assert summary.verification_commands == [verification_command]
    exit_codes = [
        json.loads(item)["data"]["exit_code"]
        for item in summary.verification_results
        if json.loads(item)["tool_name"] == "run_command"
    ]
    assert exit_codes == [1, 0]
