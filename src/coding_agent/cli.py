"""Continuous Linux-first command-line session for the coding agent."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from importlib.util import find_spec
from pathlib import Path

from coding_agent.agent.controller import AgentController, TaskReport
from coding_agent.agent.termination import TerminationPolicy
from coding_agent.application.runner import ApplicationRunner
from coding_agent.commands import render_plain_help
from coding_agent.config import (
    AgentConfig,
    ConfigurationError,
    load_project_environment,
)
from coding_agent.context.manager import CODING_AGENT_SYSTEM_PROMPT, ConversationManager
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    InteractionRequest,
    PermissionMode,
)
from coding_agent.models.deepseek import DeepSeekProvider
from coding_agent.models.streaming import ModelStreamEventKind
from coding_agent.models.types import Message, MessageRole
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.observability.live_bus import LiveEventBus
from coding_agent.permissions.gate import PermissionGate
from coding_agent.persistence.journal import PersistenceError, SessionEventKind
from coding_agent.persistence.store import SessionRecoveryStatus, SessionStore, SnapshotWriteError
from coding_agent.presentation import format_context, format_model_retry, format_plan
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolLimits
from coding_agent.tools.registry import create_default_runtime

_HELP_TEXT = render_plain_help()


def _select_frontend(
    *,
    force_plain: bool,
    force_tui: bool,
    is_terminal: bool,
    textual_available: bool,
) -> str:
    if force_plain:
        return "plain"
    if force_tui:
        if not is_terminal:
            raise ValueError("--tui requires an interactive terminal")
        if not textual_available:
            raise ValueError("--tui requires the tui optional dependency")
        return "tui"
    if is_terminal and textual_available:
        return "tui"
    return "plain"


def _is_interactive_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _textual_available() -> bool:
    return find_spec("textual") is not None


def _launch_tui(
    *,
    session_store: SessionStore,
    runner_factory: Callable[[SessionState], ApplicationRunner],
    initial_state: SessionState | None,
    project_name: str,
    model_name: str,
    permission_mode: PermissionMode,
) -> int:
    from coding_agent.ui.tui.app import CodingAgentTui, run_tui

    return run_tui(
        CodingAgentTui(
            session_store=session_store,
            runner_factory=runner_factory,
            initial_state=initial_state,
            project_name=project_name,
            model_name=model_name,
            permission_mode=permission_mode,
        )
    )


class InteractiveSession:
    def __init__(
        self,
        *,
        controller: AgentController | ApplicationRunner,
        state: SessionState,
        session_store: SessionStore | None = None,
        controller_factory: (
            Callable[[SessionState], AgentController | ApplicationRunner] | None
        ) = None,
        input_fn: Callable[[str], str] = input,
        output_fn: Callable[[str], object] = print,
    ) -> None:
        if not isinstance(controller, ApplicationRunner) and not callable(
            getattr(controller, "run_task", None)
        ):
            raise TypeError("controller must be ApplicationRunner or provide run_task()")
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
        self._terminal_streaming = output_fn is print
        self._stream_line_open = False
        self._reasoning_status_shown = False
        self._streamed_text_parts: list[str] = []
        self._unsubscribe_live_events: Callable[[], None] | None = None
        self._attach_controller(controller)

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
        if normalized == "/plan":
            self.output_fn(format_plan(self.state.current_plan))
            return True
        if normalized == "/context":
            self.output_fn(format_context(self.state.context_statistics))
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
        if isinstance(self.controller, ApplicationRunner):
            self._streamed_text_parts.clear()
            report = self._run_application_task(task)
            if report.final_text != "".join(self._streamed_text_parts):
                self._present_report(report)
            return report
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
                {
                    "reason": report.stop_reason.value,
                    "resumable": self.state.active_task_start_index is not None,
                },
            )
            try:
                self.session_store.snapshot(self.state)
            except SnapshotWriteError:
                self.output_fn(
                    "Warning: task journal is durable, but the session snapshot was not updated."
                )
        self._present_report(report)
        return report

    def show_event(self, event: AgentEvent) -> None:
        if event.kind is EventKind.MODEL_CALL_STARTED:
            self._reasoning_status_shown = False
            return
        if event.kind is EventKind.MODEL_STREAM_EVENT:
            kind = event.data.get("kind")
            delta = event.data.get("delta")
            if kind == ModelStreamEventKind.TEXT_DELTA.value and isinstance(delta, str):
                self._streamed_text_parts.append(delta)
                if self._terminal_streaming:
                    print(delta, end="", flush=True)
                    self._stream_line_open = True
                else:
                    self.output_fn(delta)
            elif kind == ModelStreamEventKind.REASONING_DELTA.value and isinstance(delta, str):
                if not self._reasoning_status_shown:
                    self._finish_stream_line()
                    self.output_fn("正在分析任务与下一步操作…")
                    self._reasoning_status_shown = True
            return
        self._finish_stream_line()
        if event.kind is EventKind.MODEL_RETRY:
            self._streamed_text_parts.clear()
            self.output_fn(format_model_retry(event.data))
        elif event.kind is EventKind.TOOL_CALL_STARTED:
            self.output_fn(f"Running tool: {event.data.get('tool_name', 'unknown')}")
        elif event.kind is EventKind.TOOL_CALL_COMPLETED:
            status = "completed" if event.data.get("success") else "failed"
            self.output_fn(f"Tool {event.data.get('tool_name', 'unknown')} {status}.")
        elif event.kind is EventKind.MODEL_CALL_FAILED:
            self.output_fn(f"Model event: {event.kind.value}.")

    def request(self, request: InteractionRequest) -> InteractionDecision:
        if not isinstance(request, InteractionRequest):
            raise TypeError("request must be InteractionRequest")
        self._finish_stream_line()
        self.output_fn(request.body)
        options = "/".join(request.options)
        prompt = f"[{options}] " if options else "response> "
        try:
            choice = self.input_fn(prompt).strip()
        except EOFError:
            return InteractionDecision(request_id=request.request_id, choice="cancel")
        if request.options:
            if choice not in request.options:
                self.output_fn("Invalid choice; interaction cancelled.")
                return InteractionDecision(request_id=request.request_id, choice="cancel")
            return InteractionDecision(request_id=request.request_id, choice=choice)
        if request.kind is InteractionKind.ASK_USER and choice:
            return InteractionDecision(
                request_id=request.request_id,
                choice="respond",
                response=choice,
            )
        return InteractionDecision(request_id=request.request_id, choice="cancel")

    def _run_application_task(self, task: str) -> TaskReport:
        runner = self.controller
        assert isinstance(runner, ApplicationRunner)
        runner.start(task)
        handled_request_id: str | None = None
        while True:
            try:
                return runner.wait(timeout=0.05)
            except TimeoutError:
                pending = runner.interaction_broker.pending_request
                if pending is None or pending.request_id == handled_request_id:
                    continue
                handled_request_id = pending.request_id
                decision = self.request(pending)
                runner.interaction_broker.respond(decision)
            except KeyboardInterrupt:
                runner.cancel()
                return runner.wait()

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
        self._finish_stream_line()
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

    def _finish_stream_line(self) -> None:
        if self._terminal_streaming and self._stream_line_open:
            print()
            self._stream_line_open = False

    def _require_session_lifecycle(
        self,
    ) -> tuple[
        SessionStore,
        Callable[[SessionState], AgentController | ApplicationRunner],
    ]:
        if self.session_store is None or self.controller_factory is None:
            raise PersistenceError("persisted session lifecycle is not configured")
        return self.session_store, self.controller_factory

    def _switch_session(
        self,
        state: SessionState,
        factory: Callable[[SessionState], AgentController | ApplicationRunner],
    ) -> None:
        controller = factory(state)
        if not isinstance(controller, ApplicationRunner) and not callable(
            getattr(controller, "run_task", None)
        ):
            raise TypeError("controller_factory must return a controller or runner")
        self.state = state
        self._attach_controller(controller)

    def _attach_controller(
        self,
        controller: AgentController | ApplicationRunner,
    ) -> None:
        if self._unsubscribe_live_events is not None:
            self._unsubscribe_live_events()
            self._unsubscribe_live_events = None
        self.controller = controller
        if isinstance(controller, ApplicationRunner):
            self._unsubscribe_live_events = controller.event_bus.subscribe(self.show_event)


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
    frontend_group = parser.add_mutually_exclusive_group()
    frontend_group.add_argument(
        "--plain",
        action="store_true",
        help="force the plain interactive CLI",
    )
    frontend_group.add_argument(
        "--tui",
        action="store_true",
        help="force the Textual TUI (requires an interactive terminal and tui extra)",
    )
    arguments = parser.parse_args(argv)

    workspace_root = Path(arguments.workspace).resolve()
    if not workspace_root.is_dir():
        parser.error(f"workspace is not an existing directory: {workspace_root}")

    try:
        frontend = _select_frontend(
            force_plain=arguments.plain,
            force_tui=arguments.tui,
            is_terminal=_is_interactive_terminal(),
            textual_available=_textual_available(),
        )
    except ValueError as exc:
        print(f"TUI error: {exc}.", file=sys.stderr)
        return 2

    try:
        config = AgentConfig.from_env(load_project_environment())
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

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
        elif arguments.new or frontend == "plain":
            recovery = session_store.create()
        else:
            sessions = session_store.list(include_archived=True)
            recovery = None if sessions else session_store.create()
    except (PersistenceError, TypeError, ValueError) as exc:
        print(f"Persistence error: {exc}", file=sys.stderr)
        return 2

    def controller_factory(state: SessionState) -> ApplicationRunner:
        bus = LiveEventBus()
        broker = InteractionBroker(
            session_store.journal(state.session_id),
            session_id=state.session_id,
            pending_request=session_store.resume(state.session_id).pending_interaction,
        )
        permission_gate = PermissionGate(PermissionMode.PLAN, broker=broker)
        provider = DeepSeekProvider.from_config(config, event_sink=bus)
        runtime = create_default_runtime(
            workspace_root,
            limits=ToolLimits(command_timeout_seconds=config.command_timeout_seconds),
            permission_gate=permission_gate,
        )
        controller = AgentController(
            provider=provider,
            runtime=runtime,
            state=state,
            max_iterations=config.max_iterations,
            termination_policy=TerminationPolicy(
                max_iterations=config.max_iterations,
                total_timeout_seconds=config.task_timeout_seconds,
            ),
            conversation_manager=ConversationManager(
                system_prompt=CODING_AGENT_SYSTEM_PROMPT,
                capabilities=provider.capabilities,
            ),
            event_sink=bus,
            permission_gate=permission_gate,
        )
        return ApplicationRunner(
            controller=controller,
            state=state,
            session_store=session_store,
            interaction_broker=broker,
            event_bus=bus,
        )

    if frontend == "tui":
        return _launch_tui(
            session_store=session_store,
            runner_factory=controller_factory,
            initial_state=None if recovery is None else recovery.state,
            project_name=workspace_root.name,
            model_name=config.model,
            permission_mode=PermissionMode.PLAN,
        )

    assert recovery is not None
    controller = controller_factory(recovery.state)
    return InteractiveSession(
        controller=controller,
        state=recovery.state,
        session_store=session_store,
        controller_factory=controller_factory,
    ).run()


if __name__ == "__main__":  # pragma: no cover - exercised by CLI smoke tests
    raise SystemExit(main())
