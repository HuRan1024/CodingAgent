from __future__ import annotations

import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest

from coding_agent.cancellation import CancellationToken
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import InteractionDecision, PermissionDecision, PermissionMode
from coding_agent.models.types import ToolCall
from coding_agent.permissions.gate import PermissionGate
from coding_agent.persistence.journal import SessionJournal
from coding_agent.tools.base import ToolContext, ToolLimits
from coding_agent.tools.registry import ToolRegistry, ToolRuntime
from coding_agent.tools.shell import BashTool, CommandPolicy


def make_runtime(
    tmp_path: Path,
    *,
    timeout: float = 2.0,
    output_chars: int = 20_000,
    cancellation_token: CancellationToken | None = None,
) -> ToolRuntime:
    registry = ToolRegistry()
    registry.register(BashTool())
    limits = ToolLimits(
        command_timeout_seconds=timeout,
        max_command_output_chars=output_chars,
    )
    return ToolRuntime(
        registry,
        ToolContext.new(
            tmp_path,
            limits=limits,
            cancellation_token=cancellation_token,
        ),
    )


def run_command(runtime: ToolRuntime, command: str):
    return runtime.execute(
        ToolCall(id="shell-1", name="run_command", arguments={"command": command})
    )


def test_bash_tool_captures_normal_output(tmp_path: Path) -> None:
    result = run_command(make_runtime(tmp_path), "printf 'hello'; printf 'warning' >&2")

    assert result.success is True
    assert result.data == {"exit_code": 0, "stdout": "hello", "stderr": "warning"}
    assert result.metadata["timed_out"] is False
    assert result.metadata["truncated"] is False
    assert result.metadata["stdout_original_chars"] == 5
    assert result.metadata["stderr_original_chars"] == 7
    assert result.metadata["duration_ms"] >= 0


def test_nonzero_exit_is_a_successful_observation(tmp_path: Path) -> None:
    result = run_command(make_runtime(tmp_path), "printf 'bad' >&2; exit 7")

    assert result.success is True
    assert result.data["exit_code"] == 7  # type: ignore[index]
    assert result.data["stderr"] == "bad"  # type: ignore[index]


def test_compound_command_stops_at_first_unhandled_failure(tmp_path: Path) -> None:
    result = run_command(
        make_runtime(tmp_path),
        "printf 'before'; false; printf 'after'",
    )

    assert result.success is True
    assert result.data["exit_code"] != 0  # type: ignore[index]
    assert result.data["stdout"] == "before"  # type: ignore[index]


def test_pipeline_reports_failure_from_any_stage(tmp_path: Path) -> None:
    result = run_command(make_runtime(tmp_path), "false | true")

    assert result.success is True
    assert result.data["exit_code"] != 0  # type: ignore[index]


def test_explicit_recovery_can_handle_nonzero_command(tmp_path: Path) -> None:
    result = run_command(make_runtime(tmp_path), "false || printf 'recovered'")

    assert result.success is True
    assert result.data["exit_code"] == 0  # type: ignore[index]
    assert result.data["stdout"] == "recovered"  # type: ignore[index]


def test_missing_bash_is_reported_as_command_error(tmp_path: Path, monkeypatch) -> None:
    def fail_to_start(*args, **kwargs):
        raise FileNotFoundError("bash missing")

    monkeypatch.setattr("coding_agent.tools.shell.subprocess.Popen", fail_to_start)
    result = run_command(make_runtime(tmp_path), "printf hello")

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "command_error"
    assert "missing" not in result.error.message


def test_large_stdout_and_stderr_are_head_tail_truncated(tmp_path: Path) -> None:
    command = "printf 'HEAD'; printf '%10000s' x; printf 'TAIL'; printf '%10000s' e >&2"
    result = run_command(make_runtime(tmp_path, output_chars=100), command)

    assert result.success is True
    stdout = result.data["stdout"]  # type: ignore[index]
    stderr = result.data["stderr"]  # type: ignore[index]
    assert stdout.startswith("HEAD") and stdout.endswith("TAIL")
    assert "truncated" in stdout and "truncated" in stderr
    assert result.metadata["truncated"] is True
    assert result.metadata["stdout_original_chars"] > 100
    assert result.metadata["stderr_original_chars"] > 100


def test_timeout_kills_process_group_and_retains_partial_output(tmp_path: Path) -> None:
    runtime = make_runtime(tmp_path, timeout=0.1)
    result = run_command(
        runtime,
        "printf 'started'; (sleep 0.5; printf late > late.txt) & wait",
    )

    assert result.success is True
    assert result.metadata["timed_out"] is True
    assert result.data["stdout"] == "started"  # type: ignore[index]
    time.sleep(0.6)
    assert not (tmp_path / "late.txt").exists()


def test_cancellation_kills_process_group_and_retains_bounded_partial_output(
    tmp_path: Path,
) -> None:
    token = CancellationToken()
    runtime = make_runtime(
        tmp_path,
        timeout=10.0,
        output_chars=20,
        cancellation_token=token,
    )
    results = []
    started_at = time.monotonic()
    worker = threading.Thread(
        target=lambda: results.append(
            run_command(
                runtime,
                "printf 'started-output'; (sleep 5; printf late > late.txt) & wait",
            )
        )
    )
    worker.start()
    time.sleep(0.1)

    token.cancel()
    worker.join(timeout=2.0)

    assert not worker.is_alive()
    assert time.monotonic() - started_at < 2.0
    result = results[0]
    assert result.success is True
    assert result.metadata["cancelled"] is True
    assert result.metadata["timed_out"] is False
    assert type(result.metadata["forced"]) is bool
    assert result.metadata["partial_output"] is True
    assert result.data["stdout"] == "started-output"  # type: ignore[index]
    time.sleep(0.2)
    assert not (tmp_path / "late.txt").exists()


def test_tool_context_rejects_non_token_cancellation_state(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="CancellationToken"):
        ToolContext.new(tmp_path, cancellation_token=object())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("command", "category"),
    [
        ("rm -rf target", "recursive_delete"),
        ("sudo id", "privilege_escalation"),
        ("shutdown -h now", "system_control"),
        ("dd if=/dev/zero of=/dev/sda", "disk_device"),
        ("git reset --hard HEAD~1", "destructive_git"),
        ("python -m pip install requests", "dependency_change"),
    ],
)
def test_command_policy_identifies_obvious_dangerous_commands(
    command: str,
    category: str,
) -> None:
    decision = CommandPolicy().check(command)

    assert decision is not None
    assert decision.category == category


def test_dangerous_command_requires_approval_without_side_effect(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    result = run_command(
        make_runtime(tmp_path),
        "rm -rf target; printf unsafe > side-effect.txt",
    )

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "approval_required"
    assert target.exists()
    assert not (tmp_path / "side-effect.txt").exists()


def test_permission_gate_approval_reaches_shell_without_second_policy_denial(
    tmp_path: Path,
) -> None:
    target = tmp_path / "target"
    target.mkdir()
    broker = InteractionBroker(
        SessionJournal.create(tmp_path / "events.jsonl"),
        session_id=str(uuid4()),
    )
    registry = ToolRegistry()
    registry.register(BashTool())
    runtime = ToolRuntime(
        registry,
        ToolContext.new(tmp_path),
        permission_gate=PermissionGate(PermissionMode.ASK, broker=broker),
    )
    results = []
    worker = threading.Thread(
        target=lambda: results.append(run_command(runtime, "rm -r target")),
        daemon=True,
    )
    worker.start()
    deadline = time.monotonic() + 1.0
    while broker.pending_request is None and time.monotonic() < deadline:
        time.sleep(0.005)
    request = broker.pending_request
    assert request is not None

    broker.respond(
        InteractionDecision(
            request_id=request.request_id,
            choice=PermissionDecision.ALLOW_ONCE.value,
        )
    )
    worker.join(timeout=1.0)

    assert not worker.is_alive()
    assert results[0].success is True
    assert not target.exists()
