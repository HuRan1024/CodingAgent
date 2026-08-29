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
from coding_agent.models.types import Message, MessageRole
from coding_agent.observability.events import ConsoleEventSink
from coding_agent.persistence.journal import PersistenceError, SessionEventKind
from coding_agent.persistence.store import SessionRecoveryStatus, SessionStore, SnapshotWriteError
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolLimits
from coding_agent.tools.registry import create_default_runtime

_HELP_TEXT = """Available commands:
  /help                 Show this help
  /new                  Create and switch to a new session
  /sessions             List sessions for this project
  /resume <session-id>  Resume a session from this project
  /rename <title>       Rename the current session
  /archive              Archive the current session
  /clear                Clear active context while retaining its journal
  /status               Show current project and session
  /exit                 Exit the session"""


class InteractiveSession:
    def __init__(
        self,
        *,
        controller: AgentController,
        state: SessionState,
        session_store: SessionStore | None = None,
        controller_factory: Callable[[SessionState], AgentController] | None = None,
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
        if session_store is not None and not isinstance(session_store, SessionStore):
            raise TypeError("session_store must be SessionStore or None")
        if controller_factory is not None and not callable(controller_factory):
            raise TypeError("controller_factory must be callable or None")
        self.controller = controller
        self.state = state
        self.session_store = session_store
        self.controller_factory = controller_factory
        self.input_fn = input_fn
        self.output_fn = output_fn

    def handle_command(self, command: str) -> bool:
        normalized = command.strip()
        if normalized == "/help":
            self.output_fn(_HELP_TEXT)
            return True
        if normalized == "/new":
            store, factory = self._require_session_lifecycle()
            created = store.create()
            self._switch_session(created.state, factory)
            self.output_fn(f"Created session {created.state.session_id}.")
            return True
        if normalized == "/sessions":
            store, _ = self._require_session_lifecycle()
            sessions = store.list(include_archived=True)
            if not sessions:
                self.output_fn("No sessions for this project.")
                return True
            for metadata in sessions:
                title = metadata.title or "Untitled session"
                archived = " archived" if metadata.archived else ""
                self.output_fn(f"{metadata.session_id}  {title}{archived}")
            return True
        if normalized.startswith("/resume"):
            session_id = normalized.removeprefix("/resume").strip()
            if not session_id:
                self.output_fn("Usage: /resume <session-id>")
                return True
            store, factory = self._require_session_lifecycle()
            recovery = store.resume(session_id)
            self._switch_session(recovery.state, factory)
            suffix = (
                " (interrupted)" if recovery.status is SessionRecoveryStatus.INTERRUPTED else ""
            )
            self.output_fn(f"Resumed session {session_id}{suffix}.")
            return True
        if normalized.startswith("/rename"):
            title = normalized.removeprefix("/rename").strip()
            if not title:
                self.output_fn("Usage: /rename <title>")
                return True
            store, _ = self._require_session_lifecycle()
            metadata = store.rename(self.state.session_id, title)
            self.output_fn(f"Renamed session to {metadata.title}.")
            return True
        if normalized == "/archive":
            store, _ = self._require_session_lifecycle()
            store.archive(self.state.session_id)
            self.output_fn("Session archived.")
            return True
        if normalized == "/clear":
            if self.session_store is None:
                self.state.clear_context()
            else:
                try:
                    self.session_store.clear_context(self.state)
                except SnapshotWriteError:
                    self.output_fn(
                        "Warning: context was journaled and cleared, but snapshot update failed."
                    )
                    return True
            self.output_fn("Session context cleared.")
            return True
        if normalized == "/status":
            if self.session_store is None:
                self.output_fn(f"Session {self.state.session_id}")
                return True
            metadata = self.session_store.resume(self.state.session_id).metadata
            title = metadata.title or "Untitled session"
            archived = " archived" if metadata.archived else " active"
            self.output_fn(
                f"Project {metadata.project_id}; session {metadata.session_id}; {title};{archived}."
            )
            return True
        if normalized == "/exit":
            return False
        self.output_fn(f"Unknown command: {normalized}. Use /help for available commands.")
        return True

    def run_task(self, task: str) -> TaskReport:
        if self.session_store is not None:
            self.session_store.ensure_title(self.state.session_id, task)
            self.session_store.append_event(
                self.state.session_id,
                SessionEventKind.USER_MESSAGE,
                {"message": Message(role=MessageRole.USER, content=task).to_dict()},
            )
        report = self.controller.run_task(task)
        if self.session_store is not None:
            self.session_store.append_event(
                self.state.session_id,
                SessionEventKind.TASK_TERMINATED,
                {"reason": report.stop_reason.value},
            )
            try:
                self.session_store.snapshot(self.state)
            except SnapshotWriteError:
                self.output_fn(
                    "Warning: task journal is durable, but the session snapshot was not updated."
                )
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
            except PersistenceError as exc:
                self.output_fn(f"Persistence error: {exc}")
                return 1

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

    def _require_session_lifecycle(
        self,
    ) -> tuple[SessionStore, Callable[[SessionState], AgentController]]:
        if self.session_store is None or self.controller_factory is None:
            raise PersistenceError("persisted session lifecycle is not configured")
        return self.session_store, self.controller_factory

    def _switch_session(
        self,
        state: SessionState,
        factory: Callable[[SessionState], AgentController],
    ) -> None:
        controller = factory(state)
        if not callable(getattr(controller, "run_task", None)):
            raise TypeError("controller_factory must return a controller")
        self.state = state
        self.controller = controller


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
    session_group = parser.add_mutually_exclusive_group()
    session_group.add_argument(
        "--new",
        action="store_true",
        help="create a new session (default)",
    )
    session_group.add_argument(
        "--resume",
        metavar="SESSION_ID",
        help="resume one session from this project",
    )
    session_group.add_argument(
        "--continue",
        dest="continue_session",
        action="store_true",
        help="resume the most recently updated active session",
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
    try:
        session_store = SessionStore(workspace_root)
        if arguments.resume is not None:
            recovery = session_store.resume(arguments.resume)
        elif arguments.continue_session:
            sessions = session_store.list()
            if not sessions:
                print("No active session is available to continue.", file=sys.stderr)
                return 2
            recovery = session_store.resume(sessions[0].session_id)
        else:
            recovery = session_store.create()
    except (PersistenceError, TypeError, ValueError) as exc:
        print(f"Persistence error: {exc}", file=sys.stderr)
        return 2

    def controller_factory(state: SessionState) -> AgentController:
        runtime = create_default_runtime(
            workspace_root,
            limits=ToolLimits(command_timeout_seconds=config.command_timeout_seconds),
        )
        return AgentController(
            provider=provider,
            runtime=runtime,
            state=state,
            max_iterations=config.max_iterations,
            conversation_manager=ConversationManager(),
            event_sink=event_sink,
        )

    controller = controller_factory(recovery.state)
    return InteractiveSession(
        controller=controller,
        state=recovery.state,
        session_store=session_store,
        controller_factory=controller_factory,
    ).run()


if __name__ == "__main__":  # pragma: no cover - exercised by CLI smoke tests
    raise SystemExit(main())
