"""Textual main-thread workbench backed by ApplicationRunner."""

from __future__ import annotations

from collections.abc import Callable

from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Static, TabbedContent, TabPane, TextArea

from coding_agent.agent.controller import TaskReport
from coding_agent.application.runner import ApplicationRunner
from coding_agent.interaction.types import InteractionDecision, PermissionMode
from coding_agent.observability.events import AgentEvent
from coding_agent.persistence.journal import PersistenceError
from coding_agent.persistence.store import SessionStore, SnapshotWriteError
from coding_agent.session import SessionState
from coding_agent.ui.tui.screens import (
    InteractionScreen,
    PanelScreen,
    SessionPickerScreen,
    SessionSelection,
)
from coding_agent.ui.tui.view_model import (
    WorkbenchState,
    append_user_message,
    reduce_event,
    with_interaction,
)
from coding_agent.ui.tui.widgets import StatusBar, TimelineView

RunnerFactory = Callable[[SessionState], ApplicationRunner]


class CodingAgentTui(App[int]):
    """One visual workbench controlling one Agent worker at a time."""

    CSS = """
    Screen {
        background: #0b1220;
        color: #dce6f2;
        layout: vertical;
    }

    #status-bar {
        height: 3;
        padding: 1 2;
        background: #132238;
        color: #9ed8ff;
        text-style: bold;
        border-bottom: solid #2b6f92;
    }

    #workspace {
        height: 1fr;
        layout: horizontal;
        padding: 1;
    }

    #timeline {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
        scrollbar-color: #2b6f92;
        scrollbar-background: #101b2d;
    }

    #sidebar {
        width: 38;
        height: 1fr;
        margin-left: 1;
        border: solid #29445e;
        background: #101b2d;
    }

    TabPane {
        padding: 1;
    }

    .panel-title {
        color: #9ed8ff;
        text-style: bold;
        margin-bottom: 1;
    }

    .timeline-card {
        width: 1fr;
        margin-bottom: 1;
        padding: 1 2;
        border: solid #29445e;
        background: #101b2d;
    }

    .user-card {
        border-left: thick #5bbcff;
    }

    .assistant-card, .reasoning-card {
        border-left: thick #8b7cf6;
    }

    .tool-card {
        margin-bottom: 1;
        border: solid #29445e;
        background: #101b2d;
    }

    .succeeded {
        border-left: thick #3fb984;
    }

    .running {
        border-left: thick #e5ad52;
    }

    .failed, .error-card {
        border-left: thick #e06767;
    }

    .empty-state {
        margin: 2;
        padding: 2;
        color: #8295aa;
        border: dashed #29445e;
        text-align: center;
    }

    #composer-shell {
        height: 8;
        padding: 0 2 1 2;
        background: #0b1220;
    }

    #composer {
        height: 5;
        border: solid #2b6f92;
        background: #101b2d;
    }

    #shortcut-bar {
        height: 2;
        padding: 0 1;
        color: #8295aa;
    }

    ModalScreen {
        align: center middle;
        background: #060b14 75%;
    }

    .modal-card {
        width: 72;
        max-width: 92%;
        height: auto;
        max-height: 84%;
        margin: 2 4;
        padding: 1 2;
        background: #132238;
        border: solid #5bbcff;
    }

    .modal-title {
        height: 2;
        color: #9ed8ff;
        text-style: bold;
    }

    .modal-summary {
        margin-bottom: 1;
        padding: 1;
        background: #101b2d;
        border: solid #29445e;
    }

    .modal-response {
        height: 6;
        margin-bottom: 1;
        border: solid #29445e;
    }

    .panel-modal {
        height: 24;
    }

    .panel-modal .modal-summary {
        height: 1fr;
        overflow-y: auto;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
    }

    .modal-actions Button {
        margin-left: 1;
    }

    .session-list {
        height: 16;
        margin-top: 1;
    }

    .session-choice {
        width: 1fr;
        height: 4;
        margin-bottom: 1;
    }

    .narrow #sidebar {
        display: none;
    }

    .narrow .modal-card {
        width: 92%;
        margin: 1 2;
    }
    """

    BINDINGS = [
        Binding("ctrl+enter", "submit_task", "Run task", priority=True),
        Binding("ctrl+c", "cancel_task", "Cancel task", priority=True),
        Binding("f2", "toggle_sidebar", "Panels"),
    ]

    def __init__(
        self,
        *,
        session_store: SessionStore,
        runner_factory: RunnerFactory,
        initial_state: SessionState | None,
        project_name: str,
        model_name: str,
        permission_mode: PermissionMode,
    ) -> None:
        super().__init__()
        if not isinstance(session_store, SessionStore):
            raise TypeError("session_store must be SessionStore")
        if not callable(runner_factory):
            raise TypeError("runner_factory must be callable")
        if initial_state is not None and not isinstance(initial_state, SessionState):
            raise TypeError("initial_state must be SessionState or None")
        if not isinstance(permission_mode, PermissionMode):
            raise TypeError("permission_mode must be PermissionMode")
        self.session_store = session_store
        self.runner_factory = runner_factory
        self.initial_state = initial_state
        self.project_name = project_name
        self.model_name = model_name
        self.permission_mode = permission_mode
        self.runner: ApplicationRunner | None = None
        self.current_session_id: str | None = None
        self.workbench_state = WorkbenchState()
        self.last_interaction_choice: str | None = None
        self._unsubscribe: Callable[[], None] | None = None
        self._presented_request_id: str | None = None

    def compose(self) -> ComposeResult:
        yield StatusBar(id="status-bar")
        with Horizontal(id="workspace"):
            yield TimelineView(id="timeline")
            with TabbedContent(initial="plan-pane", id="sidebar"):
                with TabPane("Plan", id="plan-pane"):
                    yield Static("Plan", classes="panel-title")
                    yield Static("No plan yet.", id="plan-panel")
                with TabPane("Context", id="context-pane"):
                    yield Static("Context", classes="panel-title")
                    yield Static("No context statistics yet.", id="context-panel")
                with TabPane("Session", id="session-pane"):
                    yield Static("Session", classes="panel-title")
                    yield Static("Choose a session.", id="session-panel")
        with Vertical(id="composer-shell"):
            yield TextArea(
                id="composer",
                placeholder="Describe a task. Ctrl+Enter runs; Ctrl+C cancels the worker.",
                show_line_numbers=False,
            )
            yield Static(
                "Ctrl+Enter Run   Ctrl+C Cancel   F2 Panels   /help Commands",
                id="shortcut-bar",
            )

    def on_mount(self) -> None:
        self._update_responsive_class(self.size.width)
        if self.initial_state is not None:
            self._activate_session(self.initial_state)
            return
        sessions = self.session_store.list(include_archived=True)
        if sessions:
            self.push_screen(SessionPickerScreen(sessions), self._session_selected)
        else:
            self._activate_session(self.session_store.create().state)

    def on_ready(self) -> None:
        self.set_interval(0.05, self._poll_runtime)

    def on_resize(self, event: events.Resize) -> None:
        self._update_responsive_class(event.size.width)

    def on_unmount(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self.runner is not None and self.runner.busy:
            self.runner.cancel()

    def apply_agent_event(self, event: AgentEvent) -> None:
        self.workbench_state = reduce_event(self.workbench_state, event)
        self._render_state()

    def action_submit_task(self) -> None:
        composer = self.query_one("#composer", TextArea)
        task = composer.text.strip()
        if not task or self.runner is None or self.runner.busy:
            return
        if task.startswith("/"):
            composer.load_text("")
            self._handle_command(task)
            return
        self.workbench_state = append_user_message(self.workbench_state, task)
        self._render_state()
        try:
            self.runner.start(task)
        except (PersistenceError, RuntimeError, TypeError, ValueError) as exc:
            self.notify(str(exc), severity="error")
            return
        composer.load_text("")
        composer.disabled = True

    def action_cancel_task(self) -> None:
        if self.runner is not None and self.runner.busy:
            self.runner.cancel()

    async def action_toggle_sidebar(self) -> None:
        if self.has_class("narrow"):
            await self.push_screen(
                PanelScreen(
                    plan=self._plan_text(),
                    context=self._context_text(),
                    session=self._session_text(),
                )
            )
            return
        sidebar = self.query_one("#sidebar")
        sidebar.display = not sidebar.display

    def _activate_session(self, state: SessionState) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self.runner = self.runner_factory(state)
        self.current_session_id = state.session_id
        self.workbench_state = WorkbenchState(task_status=state.phase.value)
        self._unsubscribe = self.runner.event_bus.subscribe(self._receive_worker_event)
        self._presented_request_id = None
        self._render_state()
        self._render_sessions()

    def _receive_worker_event(self, event: AgentEvent) -> None:
        if self.is_running:
            self.call_from_thread(self.apply_agent_event, event)

    def _poll_runtime(self) -> None:
        runner = self.runner
        if runner is None:
            return
        pending = runner.interaction_broker.pending_request
        if pending is None:
            self._presented_request_id = None
        elif pending.request_id != self._presented_request_id:
            self._presented_request_id = pending.request_id
            self.workbench_state = with_interaction(self.workbench_state, pending)
            self._render_state()
            self.push_screen(InteractionScreen(pending), self._interaction_decided)
        if not runner.busy:
            return
        try:
            report = runner.wait(timeout=0)
        except TimeoutError:
            return
        except RuntimeError as exc:
            self.notify(str(exc), severity="error")
            return
        self._task_finished(report)

    def _task_finished(self, report: TaskReport) -> None:
        composer = self.query_one("#composer", TextArea)
        composer.disabled = False
        composer.focus()
        if report.error:
            self.notify(report.error, severity="error")
        self._render_sessions()

    def _interaction_decided(self, decision: InteractionDecision | None) -> None:
        if decision is None or self.runner is None:
            return
        self.last_interaction_choice = decision.choice
        try:
            self.runner.interaction_broker.respond(decision)
        except ValueError as exc:
            self.notify(str(exc), severity="error")
        self.workbench_state = with_interaction(self.workbench_state, None)
        self._render_state()

    def _session_selected(self, selection: SessionSelection | None) -> None:
        if selection is None or selection[0] == "cancel":
            if self.current_session_id is None:
                self.exit(0)
            return
        try:
            recovery = (
                self.session_store.create()
                if selection[0] == "new"
                else self.session_store.resume(selection[1] or "")
            )
        except (PersistenceError, TypeError, ValueError) as exc:
            self.notify(str(exc), severity="error")
            return
        self._activate_session(recovery.state)

    def _handle_command(self, command: str) -> None:
        name, _, argument = command.partition(" ")
        try:
            if name == "/new":
                self._activate_session(self.session_store.create().state)
            elif name == "/sessions":
                self.push_screen(
                    SessionPickerScreen(self.session_store.list(include_archived=True)),
                    self._session_selected,
                )
            elif name == "/resume" and argument.strip():
                self._activate_session(self.session_store.resume(argument.strip()).state)
            elif name == "/rename" and argument.strip() and self.current_session_id:
                self.session_store.rename(self.current_session_id, argument.strip())
                self._render_sessions()
            elif name == "/archive" and self.current_session_id:
                self.session_store.archive(self.current_session_id)
                self._render_sessions()
            elif name == "/clear" and self.runner is not None:
                self.session_store.clear_context(self.runner.state)
                self.notify("Session context cleared.")
            elif name == "/status":
                self.notify(f"Session {self.current_session_id or 'not selected'}")
            elif name == "/exit":
                self.exit(0)
            elif name == "/help":
                self.notify("/new /sessions /resume ID /rename TITLE /archive /clear /status /exit")
            else:
                self.notify("Unknown or incomplete command.", severity="warning")
        except (PersistenceError, SnapshotWriteError, TypeError, ValueError) as exc:
            self.notify(str(exc), severity="error")

    def _render_state(self) -> None:
        if not self.is_mounted:
            return
        self.query_one("#timeline", TimelineView).update_state(self.workbench_state)
        self.query_one("#status-bar", StatusBar).update_status(
            project=self.project_name,
            session=self.current_session_id,
            model=self.model_name,
            permission_mode=self.permission_mode.value,
            state=self.workbench_state,
        )
        self.query_one("#plan-panel", Static).update(self._plan_text())
        self.query_one("#context-panel", Static).update(self._context_text())

    def _render_sessions(self) -> None:
        if not self.is_mounted:
            return
        self.query_one("#session-panel", Static).update(self._session_text())

    def _plan_text(self) -> str:
        return (
            "\n\n".join(
                f"[{item.status}] {item.description}\nVerify: {item.verification}"
                for item in self.workbench_state.plan
            )
            or "No plan yet."
        )

    def _context_text(self) -> str:
        return (
            "\n".join(
                f"{key}: {value}" for key, value in sorted(self.workbench_state.context.items())
            )
            or "No context statistics yet."
        )

    def _session_text(self) -> str:
        lines = []
        for metadata in self.session_store.list(include_archived=True):
            marker = "●" if metadata.session_id == self.current_session_id else "○"
            title = metadata.title or "Untitled session"
            archived = " · archived" if metadata.archived else ""
            lines.append(f"{marker} {title}{archived}\n  {metadata.session_id}")
        return "\n\n".join(lines) or "No sessions yet."

    def _update_responsive_class(self, width: int) -> None:
        self.set_class(width < 88, "narrow")


def run_tui(app: CodingAgentTui) -> int:
    result = app.run()
    return 0 if result is None else result
