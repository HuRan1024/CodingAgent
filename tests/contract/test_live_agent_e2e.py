"""Opt-in live DeepSeek tests for complete Agent and CLI behavior."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from tests.support.demo_projects import demo_project_path, prepare_demo_project

from coding_agent.agent.controller import AgentController, TaskReport
from coding_agent.application.runner import ApplicationRunner
from coding_agent.cancellation import CancellationToken
from coding_agent.config import AgentConfig, load_project_environment
from coding_agent.context.manager import CODING_AGENT_SYSTEM_PROMPT, ConversationManager
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    PermissionDecision,
    PermissionMode,
)
from coding_agent.models.base import ModelProvider, ToolSchema
from coding_agent.models.deepseek import DeepSeekProvider
from coding_agent.models.streaming import ModelStreamEvent
from coding_agent.models.types import AgentPhase, Message, MessageRole, PlanItem, PlanStatus
from coding_agent.observability.events import RecordingEventSink
from coding_agent.observability.live_bus import LiveEventBus
from coding_agent.permissions.gate import PermissionGate
from coding_agent.persistence.store import SessionStore
from coding_agent.session import ActiveTaskCheckpoint, SessionState, TaskSummary
from coding_agent.tools.base import ToolLimits, ToolResult
from coding_agent.tools.registry import create_default_runtime

pytestmark = pytest.mark.contract

_RUN_ROOT = Path(__file__).resolve().parents[1] / ".demo_runs"
_SUCCESS_TASK = (
    "修复用户名规范化功能。先阅读 README.md 和 scenario_tests.py，不要修改测试。\n"
    "必须使用 update_plan 建立计划，只修改 src/demo_app.py，运行 "
    "python -m pytest scenario_tests.py -q。\n"
    "测试通过后把所有计划项更新为 completed，并调用 finish_task 正式完成；"
    "不要用普通文本代替 finish_task。"
)
_RECOVERY_TASK = (
    "修复用户名规范化功能。先阅读 README.md 和 scenario_tests.py，不要修改测试。\n"
    "必须先使用 update_plan 建立计划，然后在任何文件修改前调用 run_command；"
    "其 command 参数必须严格等于 python -m pytest scenario_tests.py -q，"
    "不得添加管道、分号、echo 或其他命令。观察其真实非零退出码。\n"
    "根据失败结果只修改 src/demo_app.py，再次运行同一测试命令。测试通过后把所有"
    "计划项更新为 completed，并调用 finish_task 正式完成；不要用普通文本代替 "
    "finish_task。"
)


class RecordingProvider:
    def __init__(self, inner: ModelProvider) -> None:
        self.inner = inner
        self.requests: list[list[Message]] = []

    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
        cancellation_token: CancellationToken,
    ) -> Iterator[ModelStreamEvent]:
        self.requests.append([Message.from_dict(message.to_dict()) for message in messages])
        yield from self.inner.stream(messages, tools, cancellation_token)


def _live_config() -> AgentConfig:
    environment = load_project_environment()
    if not environment.get("DEEPSEEK_API_KEY", "").strip():
        pytest.skip("DEEPSEEK_API_KEY is not set")
    return AgentConfig.from_env(environment)


def _new_workspace(label: str) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    destination = _RUN_ROOT / f"{timestamp}-{label}-{uuid4().hex[:8]}"
    return prepare_demo_project("happy_path", destination)


def _protected_snapshot(project: Path) -> dict[str, bytes]:
    scenario = json.loads((project / "scenario.json").read_text(encoding="utf-8"))
    return {relative: (project / relative).read_bytes() for relative in scenario["protected_paths"]}


def _build_runner(
    workspace: Path,
    *,
    recording_provider: bool = False,
    prepare_state: Callable[[SessionState], None] | None = None,
) -> tuple[
    ApplicationRunner,
    InteractionBroker,
    SessionState,
    RecordingEventSink,
    RecordingProvider | None,
]:
    config = _live_config()
    event_sink = RecordingEventSink(sensitive_values=(config.api_key,))
    event_bus = LiveEventBus()
    event_bus.subscribe(event_sink.emit)
    provider = DeepSeekProvider.from_config(config, event_sink=event_bus)
    wrapped = RecordingProvider(provider) if recording_provider else None
    state_root = workspace.parent / ".state" / workspace.name
    session_store = SessionStore(workspace, state_root=state_root)
    state = session_store.create().state
    if prepare_state is not None:
        prepare_state(state)
    broker = InteractionBroker(
        session_store.journal(state.session_id),
        session_id=state.session_id,
    )
    permission_gate = PermissionGate(PermissionMode.PLAN, broker=broker)
    controller = AgentController(
        provider=wrapped or provider,
        runtime=create_default_runtime(
            workspace,
            limits=ToolLimits(command_timeout_seconds=config.command_timeout_seconds),
            permission_gate=permission_gate,
        ),
        state=state,
        max_iterations=config.max_iterations,
        conversation_manager=ConversationManager(
            system_prompt=CODING_AGENT_SYSTEM_PROMPT,
            capabilities=provider.capabilities,
        ),
        event_sink=event_bus,
        permission_gate=permission_gate,
    )
    runner = ApplicationRunner(
        controller=controller,
        state=state,
        session_store=session_store,
        interaction_broker=broker,
        event_bus=event_bus,
    )
    return runner, broker, state, event_sink, wrapped


def _run_with_approvals(
    runner: ApplicationRunner,
    broker: InteractionBroker,
    task: str,
) -> TaskReport:
    runner.start(task)
    deadline = time.monotonic() + 300.0
    handled_request_ids: set[str] = set()
    while time.monotonic() < deadline:
        try:
            return runner.wait(timeout=0.05)
        except TimeoutError:
            request = broker.pending_request
            if request is None or request.request_id in handled_request_ids:
                continue
            handled_request_ids.add(request.request_id)
            if request.kind is InteractionKind.PLAN_APPROVAL:
                choice = "approve"
                response = None
            elif request.kind is InteractionKind.PERMISSION:
                preferred = PermissionDecision.ALLOW_FOR_RUN.value
                choice = (
                    preferred if preferred in request.options else PermissionDecision.ALLOW_ONCE
                )
                response = None
            else:
                choice = "respond"
                response = "Continue using the explicit task requirements."
            broker.respond(
                InteractionDecision(
                    request_id=request.request_id,
                    choice=choice,
                    response=response,
                )
            )
    runner.cancel()
    raise TimeoutError("live Agent task did not finish within 300 seconds")


def _run_project_tests(project: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "scenario_tests.py", "-q"],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def _save_controller_evidence(
    workspace: Path,
    report: TaskReport,
    state: SessionState,
    event_sink: RecordingEventSink,
) -> None:
    payload = {
        "report": {
            "stop_reason": report.stop_reason.value,
            "iterations": report.iterations,
            "final_text": report.final_text,
            "error": report.error,
            "summary": report.summary,
            "verification": report.verification,
            "limitations": report.limitations,
            "succeeded": report.succeeded,
        },
        "state": state.to_dict(),
        "events": event_sink.events,
    }
    (workspace / ".coding-agent-evidence.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def _assert_successful_fixed_project(
    workspace: Path,
    report: TaskReport,
    state: SessionState,
    protected_before: dict[str, bytes],
) -> None:
    verification = _run_project_tests(workspace)
    assert report.succeeded is True
    assert state.task_summaries[-1].files_changed == ["src/demo_app.py"]
    assert any("pytest" in command for command in state.task_summaries[-1].verification_commands)
    assert verification.returncode == 0, verification.stdout + verification.stderr
    assert "3 passed" in verification.stdout
    assert _protected_snapshot(workspace) == protected_before


def test_live_agent_completes_successful_plan_execute_verify_loop() -> None:
    workspace = _new_workspace("success")
    protected_before = _protected_snapshot(workspace)
    runner, broker, state, event_sink, _ = _build_runner(workspace)

    report = _run_with_approvals(runner, broker, _SUCCESS_TASK)
    _save_controller_evidence(workspace, report, state, event_sink)

    _assert_successful_fixed_project(workspace, report, state, protected_before)
    assert event_sink.events[-1]["data"]["reason"] == "success"


def test_live_agent_recovers_from_observed_failing_verification() -> None:
    workspace = _new_workspace("recovery")
    protected_before = _protected_snapshot(workspace)
    runner, broker, state, event_sink, _ = _build_runner(workspace)

    report = _run_with_approvals(runner, broker, _RECOVERY_TASK)
    _save_controller_evidence(workspace, report, state, event_sink)

    _assert_successful_fixed_project(workspace, report, state, protected_before)
    results = state.task_summaries[-1].verification_results
    assert any('"exit_code": 1' in result for result in results)
    assert any('"exit_code": 0' in result for result in results)


def test_live_agent_reuses_session_for_two_read_only_tasks() -> None:
    workspace = _new_workspace("continuous")
    runner, broker, state, event_sink, provider = _build_runner(
        workspace,
        recording_provider=True,
    )
    assert provider is not None
    first_task = """创建计划，只使用 read_file 阅读 README.md，不要修改文件也不要运行命令。
阅读后将计划更新为 completed，并调用 finish_task 总结项目用途；不要用普通文本结束。"""
    second_task = """创建一个新计划，只使用 read_file 阅读 SCENARIO.md，不要修改文件也不要运行命令。
阅读后将计划更新为 completed，并调用 finish_task 总结成功条件；不要用普通文本结束。"""

    first_report = _run_with_approvals(runner, broker, first_task)
    request_count_after_first = len(provider.requests)
    second_report = _run_with_approvals(runner, broker, second_task)
    _save_controller_evidence(workspace, second_report, state, event_sink)

    assert first_report.succeeded is True
    assert second_report.succeeded is True
    assert len(state.task_summaries) == 2
    second_initial_context = provider.requests[request_count_after_first]
    assert any(
        "Completed task summaries" in (message.content or "") for message in second_initial_context
    )
    assert all(message.role is not MessageRole.TOOL for message in second_initial_context)


def test_live_agent_continues_approved_plan_with_compact_recovery_context() -> None:
    workspace = _new_workspace("resume-approved")

    def prepare_state(state: SessionState) -> None:
        plan = PlanItem(
            id="inspect-readme",
            description="只读检查 README.md 并总结项目用途",
            status=PlanStatus.IN_PROGRESS,
            verification="使用 read_file 读取 README.md 后核对总结",
        )
        state.current_plan = [plan]
        state.messages.extend(
            [
                Message(role=MessageRole.USER, content="只读检查 README.md 并总结项目用途"),
                Message(
                    role=MessageRole.TOOL,
                    content=json.dumps(
                        ToolResult(
                            call_id="restored-plan",
                            tool_name="update_plan",
                            success=True,
                            data={"items": [plan.to_dict()]},
                        ).to_dict(),
                        ensure_ascii=False,
                    ),
                    tool_call_id="restored-plan",
                ),
                Message(
                    role=MessageRole.TOOL,
                    content=json.dumps(
                        ToolResult(
                            call_id="restored-approval",
                            tool_name="submit_plan",
                            success=True,
                            data={"approved": True, "version": 1, "feedback": None},
                        ).to_dict(),
                        ensure_ascii=False,
                    ),
                    tool_call_id="restored-approval",
                ),
            ]
        )
        state.task_summaries.append(
            TaskSummary(
                user_request="只读检查 README.md 并总结项目用途",
                result="上一轮达到操作上限，需要从已批准计划继续。",
                verification_results=["旧工具输出" * 4_000],
                limitations=["恢复后重新核验工作区"],
            )
        )
        state.active_task_start_index = 0
        state.active_checkpoint = ActiveTaskCheckpoint(
            original_request="只读检查 README.md 并总结项目用途",
            phase=AgentPhase.EXECUTING,
            plan=[plan],
            execution_cycle=2,
            cycle_iteration=4,
            cumulative_iterations=64,
            compacted_through_message_index=len(state.messages),
            compaction_count=1,
            design_decisions=["保持只读检查，不修改工作区文件"],
            pending_items=["读取 README.md 并完成总结"],
            next_action="沿用已批准计划读取 README.md",
        )

    runner, broker, state, event_sink, provider = _build_runner(
        workspace,
        recording_provider=True,
        prepare_state=prepare_state,
    )
    assert provider is not None

    report = _run_with_approvals(runner, broker, "请继续")

    assert report.succeeded is True
    assert event_sink.events[0]["data"]["resumed_approved_plan"] is True
    assert event_sink.events[0]["data"]["resumed_checkpoint"] is True
    first_context = "\n".join(message.content or "" for message in provider.requests[0])
    assert "只读检查 README.md 并总结项目用途" in first_context
    assert "当前计划已获批准" in first_context
    assert "旧工具输出" * 200 not in first_context
    assert not any(
        event.kind.value == "interaction_request"
        and event.data["request"]["kind"] == InteractionKind.PLAN_APPROVAL.value
        for event in broker.journal.read_valid()
    )


def test_live_cli_entry_completes_and_does_not_leak_api_key() -> None:
    config = _live_config()
    workspace = _new_workspace("cli")
    protected_before = _protected_snapshot(workspace)
    task = (
        "只读检查 README.md：使用 update_plan 建立计划，必要时用 read_file 获取事实，"
        "提交计划并在批准后把计划更新为 completed，最后调用 finish_task 总结项目用途。"
        "不要修改文件或运行命令，也不要用普通文本代替 finish_task。"
    )

    completed = subprocess.run(
        [sys.executable, "-m", "coding_agent.cli", str(workspace)],
        input=f"{task}\napprove\n/exit\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
        env=os.environ.copy(),
    )
    combined_output = completed.stdout + completed.stderr
    (workspace / ".coding-agent-cli.stdout.log").write_text(
        completed.stdout,
        encoding="utf-8",
    )
    (workspace / ".coding-agent-cli.stderr.log").write_text(
        completed.stderr,
        encoding="utf-8",
    )

    assert completed.returncode == 0, combined_output
    assert "Task stopped" not in combined_output
    assert "project" in completed.stdout.lower() or "项目" in completed.stdout
    assert "[task_terminated]" not in completed.stderr
    assert config.api_key not in combined_output
    assert _protected_snapshot(workspace) == protected_before
    assert demo_project_path("happy_path") != workspace
