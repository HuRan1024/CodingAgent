"""Continuous Linux-first command-line session for the coding agent."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from coding_agent.agent.controller import AgentController, TaskReport
from coding_agent.config import (
    AgentConfig,
    ConfigurationError,
    load_project_environment,
)
from coding_agent.context.manager import ConversationManager
from coding_agent.models.deepseek import DeepSeekProvider
from coding_agent.models.types import AgentPhase
from coding_agent.observability.events import ConsoleEventSink
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolLimits
from coding_agent.tools.registry import create_default_runtime

_HELP_TEXT = """Available commands:
  /help   Show this help
  /clear  Clear in-process conversation state
  /exit   Exit the session"""


class InteractiveSession:
    def __init__(
        self,
        *,
        controller: AgentController,
        state: SessionState,
        input_fn: Callable[[str], str] = input,
        output_fn: Callable[[str], object] = print,
    ) -> None:
        if not callable(getattr(controller, "run_task", None)):
            raise TypeError("controller must provide run_task()")
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")
        if not callable(input_fn):
            raise TypeError("input_fn must be callable")
        if not callable(output_fn):
            raise TypeError("output_fn must be callable")
        self.controller = controller
        self.state = state
        self.input_fn = input_fn
        self.output_fn = output_fn

    def handle_command(self, command: str) -> bool:
        normalized = command.strip()
        if normalized == "/help":
            self.output_fn(_HELP_TEXT)
            return True
        if normalized == "/clear":
            self.state.messages.clear()
            self.state.task_summaries.clear()
            self.state.current_plan.clear()
            self.state.phase = AgentPhase.INITIALIZING
            self.state.iteration_count = 0
            self.state.consecutive_error_count = 0
            self.state.context_statistics.clear()
            self.state.active_task_start_index = None
            self.output_fn("Session state cleared.")
            return True
        if normalized == "/exit":
            return False
        self.output_fn(f"Unknown command: {normalized}. Use /help for available commands.")
        return True

    def run_task(self, task: str) -> TaskReport:
        report = self.controller.run_task(task)
        self._present_report(report)
        return report

    def run(self) -> int:
        self.output_fn("CodingAgent interactive session. Use /help for commands.")
        while True:
            try:
                value = self.input_fn("coding-agent> ")
            except EOFError:
                return 0
            except KeyboardInterrupt:
                self.output_fn("Input cancelled.")
                continue

            task = value.strip()
            if not task:
                continue
            if task.startswith("/"):
                if not self.handle_command(task):
                    return 0
                continue
            try:
                self.run_task(task)
            except KeyboardInterrupt:
                self.output_fn("Task cancelled.")

    def _present_report(self, report: TaskReport) -> None:
        if report.succeeded:
            self.output_fn(report.summary or "Task completed.")
            return
        if report.final_text:
            self.output_fn(report.final_text)
            return
        if report.error:
            self.output_fn(f"Task stopped ({report.stop_reason.value}): {report.error}")
            return
        self.output_fn(f"Task stopped: {report.stop_reason.value}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="coding-agent",
        description="Run a continuous Linux-first CodingAgent session.",
    )
    parser.add_argument(
        "workspace",
        nargs="?",
        default=".",
        help="workspace directory (default: current directory)",
    )
    arguments = parser.parse_args(argv)

    workspace_root = Path(arguments.workspace).resolve()
    if not workspace_root.is_dir():
        parser.error(f"workspace is not an existing directory: {workspace_root}")

    try:
        config = AgentConfig.from_env(load_project_environment())
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    event_sink = ConsoleEventSink(
        sys.stderr,
        sensitive_values=(config.api_key,),
    )
    provider = DeepSeekProvider.from_config(config, event_sink=event_sink)
    runtime = create_default_runtime(
        workspace_root,
        limits=ToolLimits(command_timeout_seconds=config.command_timeout_seconds),
    )
    state = SessionState.new(workspace_root)
    controller = AgentController(
        provider=provider,
        runtime=runtime,
        state=state,
        max_iterations=config.max_iterations,
        conversation_manager=ConversationManager(),
        event_sink=event_sink,
    )
    return InteractiveSession(controller=controller, state=state).run()


if __name__ == "__main__":  # pragma: no cover - exercised by CLI smoke tests
    raise SystemExit(main())
