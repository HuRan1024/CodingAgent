import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest

from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import (
    InteractionDecision,
    PermissionDecision,
    PermissionMode,
)
from coding_agent.models.types import ToolCall
from coding_agent.permissions.gate import PermissionAction, PermissionGate
from coding_agent.persistence.journal import (
    PersistenceError,
    SessionEventKind,
    SessionJournal,
)
from coding_agent.tools.base import ToolContext
from coding_agent.tools.files import ReplaceTextTool, WriteFileTool
from coding_agent.tools.registry import ToolRegistry, ToolRuntime


def _call(name: str, **arguments: object) -> ToolCall:
    return ToolCall(id=f"{name}-1", name=name, arguments=arguments)


def _context(tmp_path: Path) -> ToolContext:
    return ToolContext.new(tmp_path)


@pytest.mark.parametrize("name", ["list_directory", "read_file", "search_text"])
def test_plan_mode_allows_read_only_tools(tmp_path: Path, name: str) -> None:
    evaluation = PermissionGate(PermissionMode.PLAN).evaluate(
        _call(name, path="."),
        _context(tmp_path),
    )

    assert evaluation.action is PermissionAction.ALLOW


@pytest.mark.parametrize("name", ["update_plan", "submit_plan", "ask_user"])
def test_plan_mode_allows_planning_and_interaction_tools(
    tmp_path: Path,
    name: str,
) -> None:
    evaluation = PermissionGate(PermissionMode.PLAN).evaluate(
        _call(name),
        _context(tmp_path),
    )

    assert evaluation.action is PermissionAction.ALLOW


@pytest.mark.parametrize(
    "call",
    [
        _call("write_file", path="notes.txt", content="new"),
        _call("replace_text", path="notes.txt", old_text="old", new_text="new"),
        _call("run_command", command="pytest -q"),
    ],
)
def test_plan_mode_denies_mutating_tools(tmp_path: Path, call: ToolCall) -> None:
    evaluation = PermissionGate(PermissionMode.PLAN).evaluate(call, _context(tmp_path))

    assert evaluation.action is PermissionAction.DENY
    assert evaluation.reason == "plan mode allows only read, planning, and interaction tools"


def test_ask_mode_requires_approval_for_write_and_shell(tmp_path: Path) -> None:
    gate = PermissionGate(PermissionMode.ASK)

    write = gate.evaluate(
        _call("write_file", path="notes.txt", content="new"),
        _context(tmp_path),
    )
    command = gate.evaluate(
        _call("run_command", command="pytest -q"),
        _context(tmp_path),
    )

    assert write.action is PermissionAction.ASK
    assert write.runtime_rule_allowed is True
    assert command.action is PermissionAction.ASK


def test_accept_edits_allows_ordinary_workspace_write(tmp_path: Path) -> None:
    evaluation = PermissionGate(PermissionMode.ACCEPT_EDITS).evaluate(
        _call("write_file", path="notes.txt", content="new"),
        _context(tmp_path),
    )

    assert evaluation.action is PermissionAction.ALLOW


@pytest.mark.parametrize("path", [".env", ".env.local", "secrets/token.txt", "id_rsa"])
def test_accept_edits_requires_one_time_approval_for_sensitive_files(
    tmp_path: Path,
    path: str,
) -> None:
    evaluation = PermissionGate(PermissionMode.ACCEPT_EDITS).evaluate(
        _call("write_file", path=path, content="secret"),
        _context(tmp_path),
    )

    assert evaluation.action is PermissionAction.ASK
    assert evaluation.runtime_rule_allowed is False
    assert evaluation.reason == "sensitive files require one-time approval"


@pytest.mark.parametrize(
    "call",
    [
        _call("write_file", path="../outside.txt", content="escape"),
        _call("run_command", command="sudo rm -rf /"),
        _call("run_command", command="dd if=/dev/zero of=/dev/sda"),
    ],
)
def test_hard_denials_cannot_be_approved(tmp_path: Path, call: ToolCall) -> None:
    evaluation = PermissionGate(PermissionMode.ACCEPT_EDITS).evaluate(
        call,
        _context(tmp_path),
    )

    assert evaluation.action is PermissionAction.DENY
    assert evaluation.runtime_rule_allowed is False


def test_deleting_workspace_root_is_a_hard_denial(tmp_path: Path) -> None:
    evaluation = PermissionGate(PermissionMode.ASK).evaluate(
        _call("run_command", command="rm -rf ."),
        _context(tmp_path),
    )

    assert evaluation.action is PermissionAction.DENY
    assert evaluation.runtime_rule_allowed is False


def test_high_risk_command_can_only_be_approved_once(tmp_path: Path) -> None:
    evaluation = PermissionGate(PermissionMode.ASK).evaluate(
        _call("run_command", command="rm -rf build"),
        _context(tmp_path),
    )

    assert evaluation.action is PermissionAction.ASK
    assert evaluation.high_risk is True
    assert evaluation.runtime_rule_allowed is False


def test_runtime_rule_is_exact_to_tool_target_and_workspace(tmp_path: Path) -> None:
    gate = PermissionGate(PermissionMode.ASK)
    context = _context(tmp_path)
    approved = _call("write_file", path="notes.txt", content="first")
    evaluation = gate.evaluate(approved, context)

    gate.remember_for_run(approved, context, evaluation)

    assert (
        gate.evaluate(
            _call("write_file", path="notes.txt", content="second"),
            context,
        ).action
        is PermissionAction.ALLOW
    )
    assert (
        gate.evaluate(
            _call("write_file", path="other.txt", content="second"),
            context,
        ).action
        is PermissionAction.ASK
    )
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    assert gate.evaluate(approved, _context(other_workspace)).action is PermissionAction.ASK


def test_runtime_rule_survives_tasks_within_the_same_program_run(tmp_path: Path) -> None:
    gate = PermissionGate(PermissionMode.ASK)
    context = _context(tmp_path)
    approved = _call("write_file", path="notes.txt", content="first")
    gate.remember_for_run(approved, context, gate.evaluate(approved, context))

    gate.end_task()
    gate.begin_task()

    assert gate.evaluate(approved, context).action is PermissionAction.ALLOW


def test_tool_runtime_applies_permission_before_file_mutation(tmp_path: Path) -> None:
    registry = ToolRegistry()
    registry.register(WriteFileTool())
    runtime = ToolRuntime(
        registry,
        _context(tmp_path),
        permission_gate=PermissionGate(PermissionMode.PLAN),
    )

    result = runtime.execute(_call("write_file", path="blocked.txt", content="must not exist"))

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "permission_denied"
    assert not (tmp_path / "blocked.txt").exists()


def test_mutation_persists_permission_intent_and_result_in_order(tmp_path: Path) -> None:
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    registry = ToolRegistry()
    registry.register(WriteFileTool())
    runtime = ToolRuntime(
        registry,
        _context(tmp_path),
        permission_gate=PermissionGate(PermissionMode.ACCEPT_EDITS, journal=journal),
    )

    result = runtime.execute(_call("write_file", path="saved.txt", content="saved"))

    assert result.success is True
    assert [event.kind for event in journal.read_valid()] == [
        SessionEventKind.PERMISSION_DECISION,
        SessionEventKind.TOOL_CALL_INTENT,
        SessionEventKind.TOOL_RESULT,
    ]


def test_mutation_does_not_run_when_pre_execution_persistence_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    registry = ToolRegistry()
    registry.register(WriteFileTool())
    runtime = ToolRuntime(
        registry,
        _context(tmp_path),
        permission_gate=PermissionGate(PermissionMode.ACCEPT_EDITS, journal=journal),
    )

    def fail_append(_event) -> None:
        raise PersistenceError("injected failure")

    monkeypatch.setattr(journal, "append", fail_append)
    result = runtime.execute(_call("write_file", path="not-saved.txt", content="must not exist"))

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "persistence_error"
    assert not (tmp_path / "not-saved.txt").exists()


def test_stale_approved_preview_does_not_execute_file_mutation(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("old", encoding="utf-8")
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    broker = InteractionBroker(journal, session_id=str(uuid4()))
    registry = ToolRegistry()
    registry.register(ReplaceTextTool())
    runtime = ToolRuntime(
        registry,
        _context(tmp_path),
        permission_gate=PermissionGate(PermissionMode.ASK, broker=broker),
    )
    results = []
    worker = threading.Thread(
        target=lambda: results.append(
            runtime.execute(
                _call(
                    "replace_text",
                    path="notes.txt",
                    old_text="old",
                    new_text="approved",
                )
            )
        ),
        daemon=True,
    )
    worker.start()
    deadline = time.monotonic() + 1.0
    while broker.pending_request is None and time.monotonic() < deadline:
        time.sleep(0.005)
    request = broker.pending_request
    assert request is not None

    target.write_text("changed outside approval", encoding="utf-8")
    broker.respond(
        InteractionDecision(
            request_id=request.request_id,
            choice=PermissionDecision.ALLOW_ONCE.value,
        )
    )
    worker.join(timeout=1.0)

    assert not worker.is_alive()
    assert results[0].success is False
    assert results[0].error is not None
    assert results[0].error.type == "stale_preview"
    assert target.read_text(encoding="utf-8") == "changed outside approval"
