"""Bounded Bash execution and conservative dangerous-command checks."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TextIO

from coding_agent.models.types import JsonValue
from coding_agent.tools.base import (
    ToolContext,
    ToolExecutionError,
    ToolOutcome,
    ToolSpec,
)


@dataclass(frozen=True, slots=True)
class CommandDecision:
    category: str
    reason: str


class CommandPolicy:
    """Recognize commands that require an approval mechanism not yet present."""

    _RULES = (
        (
            "recursive_delete",
            re.compile(r"\brm\b[^\n;&|]*(?:--recursive|-[A-Za-z]*[rR][A-Za-z]*)"),
            "recursive file deletion requires approval",
        ),
        (
            "privilege_escalation",
            re.compile(r"(?:^|[\s;&|()])(?:sudo|doas|pkexec|su)(?:\s|$)"),
            "privilege escalation requires approval",
        ),
        (
            "system_control",
            re.compile(r"(?:^|[\s;&|()])(?:shutdown|reboot|poweroff|halt|systemctl)(?:\s|$)"),
            "system control requires approval",
        ),
        (
            "disk_device",
            re.compile(r"(?:^|[\s;&|()])(?:dd|mkfs(?:\.[a-z0-9]+)?|fdisk|parted|wipefs)(?:\s|$)"),
            "disk or device operations require approval",
        ),
        (
            "destructive_git",
            re.compile(r"\bgit\s+(?:reset\s+--hard|clean(?:\s|$)|checkout\s+--|restore(?:\s|$))"),
            "destructive Git operations require approval",
        ),
        (
            "dependency_change",
            re.compile(
                r"(?:"
                r"\b(?:pip|pip3)\s+(?:install|uninstall)\b|"
                r"\bpython(?:3)?\s+-m\s+pip\s+(?:install|uninstall)\b|"
                r"\b(?:apt|apt-get)\s+(?:install|remove|purge)\b|"
                r"\b(?:npm|yarn|pnpm)\s+(?:install|uninstall|add|remove)\b|"
                r"\bpoetry\s+(?:add|remove)\b|"
                r"\buv\s+(?:add|remove|pip\s+(?:install|uninstall))\b|"
                r"\bcargo\s+(?:install|uninstall)\b"
                r")"
            ),
            "dependency installation or removal requires approval",
        ),
    )

    def check(self, command: str) -> CommandDecision | None:
        normalized = command.lower()
        for category, pattern, reason in self._RULES:
            if pattern.search(normalized):
                return CommandDecision(category=category, reason=reason)
        return None


class _BoundedText:
    def __init__(self, maximum: int) -> None:
        self.maximum = maximum
        self.head_capacity = maximum // 2
        self.tail_capacity = maximum - self.head_capacity
        self.head = ""
        self.tail = ""
        self.original_chars = 0

    def append(self, chunk: str) -> None:
        self.original_chars += len(chunk)
        remaining_head = self.head_capacity - len(self.head)
        if remaining_head > 0:
            self.head += chunk[:remaining_head]
            chunk = chunk[remaining_head:]
        if chunk:
            self.tail = (self.tail + chunk)[-self.tail_capacity :]

    @property
    def truncated(self) -> bool:
        return self.original_chars > self.maximum

    def render(self) -> str:
        if not self.truncated:
            return self.head + self.tail
        return self.head + "\n... [truncated] ...\n" + self.tail


def _drain(stream: TextIO, output: _BoundedText) -> None:
    try:
        while chunk := stream.read(4096):
            output.append(chunk)
    finally:
        stream.close()


class BashTool:
    spec = ToolSpec(
        name="run_command",
        description="Run one Bash command in the workspace with bounded output.",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "minLength": 1},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    )

    def __init__(self, policy: CommandPolicy | None = None) -> None:
        self.policy = policy or CommandPolicy()

    def run(self, arguments: Mapping[str, JsonValue], context: ToolContext) -> ToolOutcome:
        command = str(arguments["command"])
        decision = self.policy.check(command)
        if decision is not None:
            raise ToolExecutionError(
                "approval_required",
                decision.reason,
                {"category": decision.category},
            )

        maximum = context.limits.max_command_output_chars
        stdout = _BoundedText(maximum)
        stderr = _BoundedText(maximum)
        started = time.monotonic()
        process: subprocess.Popen[str] | None = None
        try:
            process = subprocess.Popen(
                [
                    "bash",
                    "-lc",
                    'bash -o errexit -o pipefail -c "$1"',
                    "coding-agent",
                    command,
                ],
                cwd=context.workspace_root,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=True,
            )
            assert process.stdout is not None
            assert process.stderr is not None
            readers = [
                threading.Thread(target=_drain, args=(process.stdout, stdout)),
                threading.Thread(target=_drain, args=(process.stderr, stderr)),
            ]
            for reader in readers:
                reader.start()

            timed_out = False
            try:
                process.wait(timeout=context.limits.command_timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                self._terminate_process_group(process)
            for reader in readers:
                reader.join()
        except (OSError, subprocess.SubprocessError) as exc:
            if process is not None and process.poll() is None:
                self._terminate_process_group(process)
            raise ToolExecutionError("command_error", "Bash command could not be executed") from exc

        duration_ms = round((time.monotonic() - started) * 1000)
        return ToolOutcome(
            data={
                "exit_code": process.returncode,
                "stdout": stdout.render(),
                "stderr": stderr.render(),
            },
            metadata={
                "duration_ms": duration_ms,
                "timed_out": timed_out,
                "truncated": stdout.truncated or stderr.truncated,
                "stdout_original_chars": stdout.original_chars,
                "stderr_original_chars": stderr.original_chars,
            },
        )

    @staticmethod
    def _terminate_process_group(process: subprocess.Popen[str]) -> None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=0.5)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
