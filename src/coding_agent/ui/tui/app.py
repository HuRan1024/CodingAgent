"""Single-column Textual workbench backed by ApplicationRunner."""

from __future__ import annotations

import time
from collections.abc import Callable

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, OptionList, Static, TextArea

from coding_agent.agent.controller import TaskReport
from coding_agent.agent.termination import TerminationReason
from coding_agent.application.runner import ApplicationRunner
from coding_agent.commands import SLASH_COMMANDS, SlashCommandSpec, filter_commands
from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    InteractionRequest,
    PermissionMode,
)
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.persistence.journal import PersistenceError
from coding_agent.persistence.store import SessionStore, SnapshotWriteError
from coding_agent.session import SessionState
from coding_agent.ui.tui.screens import SessionPickerScreen, SessionSelection
from coding_agent.ui.tui.view_model import (
    WorkbenchState,
    append_user_message,
    reduce_event,
    with_interaction,
    workbench_from_session,
)
from coding_agent.ui.tui.widgets import (
    BottomSurfaceMode,
    ComposerTextArea,
    InlineInteractionPanel,
    InteractionResponseTextArea,
    TimelineView,
)

RunnerFactory = Callable[[SessionState], ApplicationRunner]


class CodingAgentTui(App[int]):
    """One compact visual workbench controlling one worker at a time."""

    CSS = """
    Screen {
        background: $background;
        color: $text;
        align-horizontal: center;
    }

    #main-column {
        width: 100%;
        max-width: 100;
        height: 1fr;
    }

    #header {
        height: 2;
        padding: 0 1;
        color: $text;
        text-style: bold;
        border-bottom: solid $panel;
    }

    #timeline {
        width: 1fr;
        height: 1fr;
        padding: 1 2 0 2;
        scrollbar-color: $primary-muted;
        scrollbar-background: $background;
    }

    #timeline-history, #timeline-live {
        width: 1fr;
        height: auto;
    }

    .timeline-entry {
        width: 1fr;
        height: auto;
    }

    .message {
        width: 92%;
        height: auto;
        margin: 0 0 2 0;
        padding: 1 2;
        background: $surface;
    }

    .message-label {
        height: auto;
        margin-bottom: 1;
        color: $text-muted;
        text-style: bold;
    }

    .message-body {
        width: 1fr;
        height: auto;
    }

    .user-message {
        width: 78%;
        offset-x: 22%;
        background: $boost;
        border-right: thick $primary-muted;
    }

    .assistant-message {
        border-left: thick $accent-muted;
    }

    .error-message {
        color: $error;
        border-left: thick $error-muted;
    }

    .status-message {
        color: $text-muted;
        border-left: thick $warning-muted;
    }

    .message-markdown {
        height: auto;
        background: transparent;
        padding: 0;
    }

    .message-markdown MarkdownParagraph {
        margin-bottom: 1;
    }

    .message-markdown MarkdownBulletList Horizontal,
    .message-markdown MarkdownOrderedList Horizontal {
        margin-bottom: 1;
    }

    .message-markdown MarkdownHeader {
        margin: 1 0;
    }

    .tool-group {
        width: 1fr;
        height: auto;
        margin: 0 2 1 2;
        color: $text-muted;
        background: $surface;
        border: solid $panel;
    }

    .reasoning-status {
        width: auto;
        height: 1;
        margin: 0 2 1 2;
        color: $text-muted;
    }

    .tool-group.running {
        border-left: thick $warning-muted;
    }

    .tool-group.failed {
        border-left: thick $error-muted;
    }

    .tool-details {
        padding: 0 1;
        color: $text-muted;
    }

    .empty-state {
        margin: 2 3;
        padding: 2;
        color: $text;
        text-style: bold;
        border: dashed $panel;
        text-align: center;
    }

    #bottom-shell {
        width: 1fr;
        height: auto;
        max-height: 80%;
        padding: 0 2 1 2;
        background: $background;
    }

    #working-indicator, #plan-strip, #new-content-indicator {
        width: 1fr;
        height: 1;
        padding: 0 1;
        color: $text-muted;
    }

    #working-indicator {
        color: $warning;
    }

    #new-content-indicator {
        min-width: 20;
        background: transparent;
        color: $primary;
        border: none;
    }

    #composer {
        width: 1fr;
        height: 3;
        min-height: 3;
        max-height: 7;
        border: solid $primary-muted;
        background: $surface;
    }

    #composer .text-area--placeholder {
        color: $text;
        text-style: bold;
    }

    #footer {
        width: 1fr;
        height: 1;
        padding: 0 1;
        color: $text-muted;
    }

    .bottom-surface {
        display: none;
        width: 1fr;
        height: auto;
        max-height: 11;
        margin-top: 1;
        padding: 1 2;
        color: $text-muted;
        background: $surface;
        border: solid $panel;
    }

    #command-panel {
        height: auto;
        max-height: 8;
        padding: 0 1;
        scrollbar-size-vertical: 1;
        scrollbar-color: $primary-muted;
        scrollbar-background: $surface;
    }

    #command-panel > .option-list--option {
        padding: 0 1;
    }

    #command-panel > .option-list--option-highlighted {
        color: $text;
        background: $primary-muted;
        text-style: bold;
    }

    .surface-title {
        height: 1;
        color: $text;
        text-style: bold;
    }

    .surface-body {
        height: auto;
        color: $text-muted;
    }

    #interaction-panel {
        max-height: 26;
        scrollbar-size-vertical: 1;
        scrollbar-color: $primary-muted;
        scrollbar-background: $surface;
    }

    #resume-surface {
        max-height: 7;
    }

    #resume-task {
        width: 24;
        min-width: 18;
        height: 2;
        min-height: 2;
        margin-top: 1;
        color: $text;
        background: $surface;
        border: solid $panel;
    }

    #resume-task:hover, #resume-task:focus {
        background: $boost;
        border-left: thick $primary-muted;
    }

    #end-resume-task {
        width: 24;
        min-width: 18;
        height: 2;
        min-height: 2;
        margin-left: 1;
        color: $text-muted;
        background: $surface;
        border: solid $panel;
    }

    #interaction-summary {
        max-height: 7;
        overflow-y: auto;
    }

    #interaction-response {
        height: 4;
        margin-top: 1;
        border: solid $panel;
    }

    #interaction-hint {
        height: auto;
        margin-top: 1;
        color: $text-muted;
    }

    #interaction-options {
        height: auto;
        max-height: 8;
        margin-top: 1;
        scrollbar-size-vertical: 1;
        scrollbar-color: $primary-muted;
        scrollbar-background: $surface;
    }

    #interaction-options Button {
        width: 72%;
        min-width: 36;
        max-width: 64;
        min-height: 3;
        height: auto;
        margin-bottom: 1;
        padding: 0 1;
        text-align: left;
        content-align: left middle;
    }

    #interaction-options .interaction-option {
        color: $text;
        background: $surface;
        border: solid $panel;
    }

    #interaction-options .interaction-choice {
        color: $text;
        background: $surface;
        border: solid $panel;
    }

    #interaction-options .interaction-option:hover,
    #interaction-options .interaction-option:focus,
    #interaction-options .interaction-choice:hover,
    #interaction-options .interaction-choice:focus {
        border-left: thick $primary-muted;
        background: $boost;
    }

    #interaction-options .interaction-approve,
    #interaction-options .interaction-freeform {
        border-left: thick $accent-muted;
    }

    #interaction-options .permission-choice {
        width: 42;
        min-width: 28;
        max-width: 56;
        height: 3;
        min-height: 3;
        margin-bottom: 0;
        border-left: thick $panel;
    }

    ModalScreen {
        align: center middle;
        background: $background 80%;
    }

    .modal-card {
        width: 76;
        max-width: 92%;
        height: auto;
        max-height: 84%;
        padding: 1 2;
        background: $surface;
        border: solid $primary-muted;
    }

    .modal-title {
        height: 2;
        color: $text;
        text-style: bold;
    }

    .modal-summary {
        height: auto;
        margin-bottom: 1;
        color: $text-muted;
    }

    .session-list {
        height: 18;
    }

    .session-choice {
        width: 1fr;
        height: 4;
        margin-bottom: 1;
    }
    """

    BINDINGS = [
        Binding("ctrl+c", "cancel_task", "取消任务", priority=True),
        Binding("escape", "close_surface", "关闭面板", priority=True),
        Binding("up", "command_previous", show=False, priority=True),
        Binding("down", "command_next", show=False, priority=True),
        Binding("tab", "command_complete", show=False, priority=True),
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
        self.bottom_surface_mode = BottomSurfaceMode.NONE
        self.last_interaction_choice: str | None = None
        self._unsubscribe: Callable[[], None] | None = None
        self._presented_request_id: str | None = None
        self._task_started_at: float | None = None
        self._command_matches: tuple[SlashCommandSpec, ...] = ()
        self._command_index = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="main-column"):
            yield Static("CodingAgent", id="header")
            yield TimelineView(id="timeline")
            with Vertical(id="bottom-shell"):
                yield Button("有新内容 · 跳到底部", id="new-content-indicator")
                yield Static("正在处理 · 0s", id="working-indicator")
                yield Static("", id="plan-strip")
                yield ComposerTextArea(
                    id="composer",
                    placeholder="输入任务或 / 命令",
                    show_line_numbers=False,
                )
                yield OptionList(
                    id="command-panel",
                    classes="bottom-surface",
                    compact=True,
                    markup=False,
                )
                with VerticalScroll(id="help-surface", classes="bottom-surface"):
                    yield Static("", id="help-content")
                with VerticalScroll(id="plan-surface", classes="bottom-surface"):
                    yield Static("", id="plan-content")
                with VerticalScroll(id="context-surface", classes="bottom-surface"):
                    yield Static("", id="context-content")
                with VerticalScroll(id="sessions-surface", classes="bottom-surface"):
                    yield Static("", id="sessions-content")
                with Vertical(id="resume-surface", classes="bottom-surface"):
                    yield Static("检测到尚未完成的任务", classes="surface-title")
                    yield Static(
                        "将从已保存的检查点继续；不会重新发送中断前的旧回复。",
                        classes="surface-body",
                    )
                    with Horizontal():
                        yield Button("继续中断任务", id="resume-task")
                        yield Button("结束该任务", id="end-resume-task")
                yield InlineInteractionPanel(id="interaction-panel", classes="bottom-surface")
                yield Static("", id="footer")

    def on_mount(self) -> None:
        self._hide_transient_widgets()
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

    def on_unmount(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self.runner is not None and self.runner.busy:
            self.runner.cancel()

    async def on_event(self, event: events.Event) -> None:
        """Ignore a mouse target removed by an immediately preceding recompose."""

        if isinstance(event, events.MouseDown) and not event.is_forwarded:
            select_widget, _ = self.screen.get_widget_and_offset_at(event.x, event.y)
            if select_widget is not None and not select_widget.is_attached:
                self.screen.refresh(layout=True)
                return
        await super().on_event(event)

    def on_composer_text_area_submitted(self, _: ComposerTextArea.Submitted) -> None:
        self.action_submit_task()

    def on_interaction_response_text_area_submitted(
        self,
        _: InteractionResponseTextArea.Submitted,
    ) -> None:
        self._submit_interaction_response()

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area.id != "composer":
            return
        composer = self.query_one("#composer", ComposerTextArea)
        composer.resize_for_content()
        value = composer.text
        if value.startswith("/") and "\n" not in value:
            self._command_matches = filter_commands(value)
            self._command_index = 0
            self._set_surface(BottomSurfaceMode.COMMANDS)
            self._render_command_panel()
        elif self.bottom_surface_mode is BottomSurfaceMode.COMMANDS:
            self._set_surface(BottomSurfaceMode.NONE)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "new-content-indicator":
            self.action_jump_to_latest()
            return
        if event.button.id == "resume-task":
            self._set_surface(BottomSurfaceMode.NONE)
            composer = self.query_one("#composer", ComposerTextArea)
            composer.load_text("继续")
            self.action_submit_task()
            return
        if event.button.id == "end-resume-task" and self.runner is not None:
            try:
                self.runner.abandon_interrupted_task()
            except (PersistenceError, RuntimeError, TypeError, ValueError) as exc:
                self.notify(str(exc), severity="error")
                return
            self.workbench_state = workbench_from_session(self.runner.state)
            self._set_surface(BottomSurfaceMode.NONE)
            self._render_state()
            return
        if not (event.button.id or "").startswith("choice-"):
            return
        choice = event.button.name
        panel = self.query_one("#interaction-panel", InlineInteractionPanel)
        request = panel.request
        if not choice or request is None:
            return
        response = self.query_one("#interaction-response", TextArea)
        if (
            choice in {"modify", "respond"}
            and request.kind in {InteractionKind.PLAN_APPROVAL, InteractionKind.ASK_USER}
            and not response.display
        ):
            panel.begin_response()
            self.call_after_refresh(self._focus_interaction_response)
            return
        response_text = response.text.strip()
        if choice in {"modify", "respond"} and not response_text:
            self.notify("请先输入内容。", severity="warning")
            self.query_one("#interaction-response", TextArea).focus()
            return
        self._interaction_decided(
            InteractionDecision(
                request_id=request.request_id,
                choice=choice,
                response=response_text or None,
            )
        )

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id != "command-panel" or not self._command_matches:
            return
        self._command_index = event.option_index
        self.action_command_complete()
        self.query_one("#composer", ComposerTextArea).focus()

    def apply_agent_event(self, event: AgentEvent) -> None:
        self.workbench_state = reduce_event(self.workbench_state, event)
        if (
            event.kind is EventKind.TASK_TERMINATED
            and self.bottom_surface_mode is BottomSurfaceMode.PLAN
        ):
            self._set_surface(BottomSurfaceMode.NONE)
        self._render_state()

    def action_submit_task(self) -> None:
        composer = self.query_one("#composer", ComposerTextArea)
        task = composer.text.strip()
        if not task or self.runner is None:
            return
        if task.startswith("/"):
            name = task.partition(" ")[0]
            command = next((item for item in SLASH_COMMANDS if item.name == name), None)
            if self.runner.busy and (command is None or command.requires_idle):
                self.notify("任务运行中，此命令需要等待当前任务结束。", severity="warning")
                return
            composer.load_text("")
            self._handle_command(task)
            return
        if self.runner.busy:
            return
        self.workbench_state = append_user_message(self.workbench_state, task)
        self._render_state()
        try:
            self.runner.start(task)
        except (PersistenceError, RuntimeError, TypeError, ValueError) as exc:
            self.notify(str(exc), severity="error")
            return
        self._task_started_at = time.monotonic()
        composer.load_text("")
        self._render_working()

    def action_cancel_task(self) -> None:
        if self.runner is not None and self.runner.busy:
            self.runner.cancel()

    def action_close_surface(self) -> None:
        if self.bottom_surface_mode is BottomSurfaceMode.INTERACTION:
            panel = self.query_one("#interaction-panel", InlineInteractionPanel)
            if panel.request is not None:
                self._interaction_decided(
                    InteractionDecision(request_id=panel.request.request_id, choice="cancel")
                )
                return
        self._set_surface(BottomSurfaceMode.NONE)
        self.query_one("#composer", ComposerTextArea).focus()

    def action_command_previous(self) -> None:
        if self.bottom_surface_mode is BottomSurfaceMode.COMMANDS and self._command_matches:
            self._command_index = (self._command_index - 1) % len(self._command_matches)
            self._highlight_command()
            return
        self.query_one("#composer", ComposerTextArea).action_cursor_up()

    def action_command_next(self) -> None:
        if self.bottom_surface_mode is BottomSurfaceMode.COMMANDS and self._command_matches:
            self._command_index = (self._command_index + 1) % len(self._command_matches)
            self._highlight_command()
            return
        self.query_one("#composer", ComposerTextArea).action_cursor_down()

    def action_command_complete(self) -> None:
        composer = self.query_one("#composer", ComposerTextArea)
        if self.bottom_surface_mode is BottomSurfaceMode.COMMANDS and self._command_matches:
            selected = self._command_matches[self._command_index]
            suffix = " " if "<" in selected.usage else ""
            composer.load_text(selected.name + suffix)
            composer.move_cursor((0, len(composer.text)))
            return
        composer.insert("    ")

    def action_jump_to_latest(self) -> None:
        timeline = self.query_one("#timeline", TimelineView)
        timeline.jump_to_latest()
        self.query_one("#new-content-indicator").display = False

    def _activate_session(self, state: SessionState) -> None:
        interrupted = state.active_task_start_index is not None
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self.runner = self.runner_factory(state)
        self.current_session_id = state.session_id
        self.workbench_state = workbench_from_session(state)
        self._unsubscribe = self.runner.event_bus.subscribe(self._receive_worker_event)
        self._presented_request_id = None
        self._task_started_at = None
        self._set_surface(BottomSurfaceMode.NONE)
        self._render_state()
        if interrupted:
            self._set_surface(BottomSurfaceMode.RESUME)

    def _receive_worker_event(self, event: AgentEvent) -> None:
        if self.is_running:
            self.call_from_thread(self.apply_agent_event, event)

    def _poll_runtime(self) -> None:
        if not self.is_running:
            return
        runner = self.runner
        if runner is None:
            return
        self._render_working()
        if not runner.busy:
            return
        pending = runner.interaction_broker.pending_request
        if pending is None:
            self._presented_request_id = None
        elif pending.request_id != self._presented_request_id:
            self._presented_request_id = pending.request_id
            self.workbench_state = with_interaction(self.workbench_state, pending)
            self._show_interaction(pending)
            self._render_state()
        try:
            report = runner.wait(timeout=0)
        except TimeoutError:
            return
        except RuntimeError as exc:
            self.notify(str(exc), severity="error")
            return
        self._task_finished(report)

    def _task_finished(self, report: TaskReport) -> None:
        self._task_started_at = None
        self._render_working()
        composer = self.query_one("#composer", ComposerTextArea)
        composer.display = True
        composer.focus()
        if report.error:
            self.notify(report.error, severity="error")
        elif report.stop_reason is TerminationReason.MAX_ITERATIONS:
            self.notify(
                "已达到本轮操作上限；输入“继续”可沿用已批准计划和已有上下文。",
                severity="warning",
            )
        elif report.stop_reason is TerminationReason.CONSECUTIVE_ERRORS:
            self.notify(
                "连续操作失败，任务已暂停；恢复时会保留原始需求与计划。",
                severity="warning",
            )
        elif report.stop_reason is TerminationReason.TOTAL_TIMEOUT:
            self.notify("任务达到最长运行时间并已暂停；输入“继续”可恢复。", severity="warning")
        self._render_state()

    def _show_interaction(self, request: InteractionRequest) -> None:
        self._set_surface(BottomSurfaceMode.INTERACTION)
        self.query_one("#composer", ComposerTextArea).display = False
        self.query_one("#interaction-panel", InlineInteractionPanel).show_request(request)
        self.call_after_refresh(self._focus_interaction_response)

    def _focus_interaction_response(self) -> None:
        response = self.query_one("#interaction-response", InteractionResponseTextArea)
        if response.display:
            response.focus()

    def _submit_interaction_response(self) -> None:
        panel = self.query_one("#interaction-panel", InlineInteractionPanel)
        request = panel.request
        if request is None:
            return
        response = self.query_one("#interaction-response", InteractionResponseTextArea)
        response_text = response.text.strip()
        if not response_text:
            self.notify("请先输入内容。", severity="warning")
            return
        choice = (
            "modify"
            if request.kind is InteractionKind.PLAN_APPROVAL
            else "respond"
            if request.kind is InteractionKind.ASK_USER
            else None
        )
        if choice is None:
            return
        self._interaction_decided(
            InteractionDecision(
                request_id=request.request_id,
                choice=choice,
                response=response_text,
            )
        )

    def _interaction_decided(self, decision: InteractionDecision | None) -> None:
        if decision is None or self.runner is None:
            return
        self.last_interaction_choice = decision.choice
        try:
            self.runner.interaction_broker.respond(decision)
        except ValueError as exc:
            self.notify(str(exc), severity="error")
            return
        self.workbench_state = with_interaction(self.workbench_state, None)
        self.query_one("#interaction-panel", InlineInteractionPanel).clear_request()
        composer = self.query_one("#composer", ComposerTextArea)
        composer.display = True
        self._set_surface(BottomSurfaceMode.NONE)
        composer.focus()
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
                self._set_surface(BottomSurfaceMode.SESSIONS)
            elif name == "/resume" and argument.strip():
                self._activate_session(self.session_store.resume(argument.strip()).state)
            elif name == "/rename" and argument.strip() and self.current_session_id:
                self.session_store.rename(self.current_session_id, argument.strip())
                self._render_state()
            elif name == "/archive" and self.current_session_id:
                self.session_store.archive(self.current_session_id)
                self._render_state()
            elif name == "/clear" and self.runner is not None:
                self.session_store.clear_context(self.runner.state)
                self.workbench_state = workbench_from_session(self.runner.state)
                self.notify("已清除活动上下文。")
                self._render_state()
            elif name == "/plan":
                self._set_surface(BottomSurfaceMode.PLAN)
            elif name == "/context":
                self._set_surface(BottomSurfaceMode.CONTEXT)
            elif name == "/compact" and self.runner is not None:
                if self.runner.request_context_compaction():
                    self.notify("将在当前安全边界整理上下文。")
                else:
                    self.notify("当前没有正在运行的任务。", severity="warning")
            elif name == "/status":
                self._set_surface(BottomSurfaceMode.SESSIONS)
            elif name == "/exit":
                self.exit(0)
            elif name == "/help":
                self._set_surface(BottomSurfaceMode.HELP)
            else:
                self.notify("命令未知或缺少参数。", severity="warning")
        except (PersistenceError, SnapshotWriteError, TypeError, ValueError) as exc:
            self.notify(str(exc), severity="error")
        self._render_surface_content()

    def _set_surface(self, mode: BottomSurfaceMode) -> None:
        self.bottom_surface_mode = mode
        if not self.is_mounted:
            return
        surface_ids = {
            BottomSurfaceMode.COMMANDS: "#command-panel",
            BottomSurfaceMode.HELP: "#help-surface",
            BottomSurfaceMode.PLAN: "#plan-surface",
            BottomSurfaceMode.CONTEXT: "#context-surface",
            BottomSurfaceMode.SESSIONS: "#sessions-surface",
            BottomSurfaceMode.INTERACTION: "#interaction-panel",
            BottomSurfaceMode.RESUME: "#resume-surface",
        }
        for surface_id in surface_ids.values():
            self.query_one(surface_id).display = False
        selected = surface_ids.get(mode)
        if selected is not None:
            self.query_one(selected).display = True

    def _render_command_panel(self) -> None:
        panel = self.query_one("#command-panel", OptionList)
        if not self._command_matches:
            panel.set_options(["没有匹配的命令"])
            panel.highlighted = None
            return
        options = []
        for command in self._command_matches:
            prompt = Text()
            prompt.append(command.usage, style="bold")
            prompt.append(f"  {command.description_zh}")
            options.append(prompt)
        panel.set_options(options)
        self._highlight_command()

    def _highlight_command(self) -> None:
        panel = self.query_one("#command-panel", OptionList)
        panel.highlighted = self._command_index if self._command_matches else None

    def _render_surface_content(self) -> None:
        if not self.is_mounted:
            return
        help_lines = ["命令"]
        help_lines.extend(
            f"{command.usage:<24} {command.description_zh}" for command in SLASH_COMMANDS
        )
        self.query_one("#help-content", Static).update("\n".join(help_lines))
        self.query_one("#plan-content", Static).update(f"计划\n{self._plan_text()}")
        self.query_one("#context-content", Static).update(f"上下文\n{self._context_text()}")
        self.query_one("#sessions-content", Static).update(f"会话\n{self._session_text()}")

    def _render_state(self) -> None:
        if not self.is_mounted:
            return
        timeline = self.query_one("#timeline", TimelineView)
        timeline.update_state(self.workbench_state)
        self.query_one("#new-content-indicator").display = timeline.has_new_content
        self.query_one("#header", Static).update(
            f"{self.project_name}  ·  {self._current_session_title()}"
        )
        self.query_one("#plan-strip", Static).update(self._plan_strip_text())
        self.query_one("#plan-strip").display = bool(self.workbench_state.plan)
        estimated_tokens = self.workbench_state.context.get("estimated_tokens")
        estimated_chars = self.workbench_state.context.get("estimated_chars")
        if type(estimated_tokens) is int:
            context_label = f"上下文 {estimated_tokens} tokens"
        elif type(estimated_chars) is int:
            context_label = f"上下文 {estimated_chars} 字符"
        else:
            context_label = "上下文 暂无"
        self.query_one("#footer", Static).update(
            f"{self.model_name} · {self._permission_mode_label()} · {context_label}"
            "    Enter 提交 · Ctrl+Enter 换行 · Ctrl+C 取消 · / 命令"
        )
        self._render_surface_content()
        self._render_working()

    def _render_working(self) -> None:
        if not self.is_mounted:
            return
        runner_busy = self.runner is not None and self.runner.busy
        indicator = self.query_one("#working-indicator", Static)
        indicator.display = runner_busy
        if not runner_busy:
            return
        elapsed = (
            0 if self._task_started_at is None else int(time.monotonic() - self._task_started_at)
        )
        stage = {
            "planning": "正在规划",
            "executing": "正在执行",
            "verifying": "正在验证",
        }.get(self.workbench_state.task_status, "正在处理")
        indicator.update(f"{stage} · {elapsed}s")

    def _hide_transient_widgets(self) -> None:
        self.query_one("#working-indicator").display = False
        self.query_one("#plan-strip").display = False
        self.query_one("#new-content-indicator").display = False
        self._set_surface(BottomSurfaceMode.NONE)

    def _plan_text(self) -> str:
        if not self.workbench_state.plan:
            return "暂无活动计划。"
        status_labels = {
            "pending": "待处理",
            "in_progress": "进行中",
            "completed": "已完成",
            "blocked": "已阻塞",
        }
        lines = []
        for item in self.workbench_state.plan:
            lines.append(f"[{status_labels.get(item.status, item.status)}] {item.description}")
            lines.append(f"  验证：{item.verification}")
        return "\n".join(lines)

    def _context_text(self) -> str:
        statistics = self.workbench_state.context
        if not statistics:
            return "暂无上下文统计。"
        token_budget = statistics.get("budget_tokens")
        if isinstance(token_budget, int):
            estimated = statistics.get("estimated_tokens", "未知")
            actual = statistics.get("actual_prompt_tokens", "暂无")
            lines = [
                f"模型窗口：{statistics.get('context_window_tokens', '未知')} tokens；"
                f"最大输出：{statistics.get('max_output_tokens', '未知')} tokens",
                f"输入预算：估算 {estimated} / 有效上限 "
                f"{statistics.get('effective_input_tokens', token_budget)} tokens；"
                f"最近实际输入 {actual}",
                f"压缩阈值：{statistics.get('compact_trigger_tokens', '未知')}；"
                f"目标：{statistics.get('compact_target_tokens', '未知')}；"
                f"累计压缩 {statistics.get('compaction_count', 0)} 次",
                f"执行周期：{statistics.get('execution_cycle', 1)}；"
                f"累计模型轮次：{statistics.get('cumulative_iterations', 0)}",
            ]
        else:
            estimated = statistics.get("estimated_chars", "未知")
            budget = statistics.get("budget_chars", "未知")
            lines = [f"上下文估算：{estimated} / {budget} 字符"]
        omitted = statistics.get("omitted_messages", 0)
        truncated = statistics.get("truncated_tool_messages", 0)
        usage = statistics.get("api_usage")
        if isinstance(usage, dict):
            lines.append(
                "最近 API 用量："
                f"输入 {usage.get('prompt_tokens', '未知')} + "
                f"输出 {usage.get('completion_tokens', '未知')} = "
                f"总计 {usage.get('total_tokens', '未知')} tokens"
            )
        else:
            lines.append("最近 API 用量：暂无")
        lines.append(f"上下文裁剪：省略 {omitted} 条消息；截断 {truncated} 条工具消息")
        if statistics.get("exhausted") is True:
            lines.append("上下文状态：已耗尽")
        return "\n".join(lines)

    def _permission_mode_label(self) -> str:
        mode = self.permission_mode
        if self.runner is not None:
            gate = getattr(self.runner.controller, "permission_gate", None)
            effective_mode = getattr(gate, "effective_mode", None)
            if isinstance(effective_mode, PermissionMode):
                mode = effective_mode
        return {
            PermissionMode.PLAN: "计划模式",
            PermissionMode.ASK: "询问模式",
            PermissionMode.ACCEPT_EDITS: "接受编辑",
        }[mode]

    def _plan_strip_text(self) -> str:
        plan = self.workbench_state.plan
        if not plan:
            return ""
        completed = sum(item.status == "completed" for item in plan)
        current = next(
            (item.description for item in plan if item.status == "in_progress"),
            plan[-1].description,
        )
        return f"计划 {completed}/{len(plan)} · {current}"

    def _session_text(self) -> str:
        lines = []
        for metadata in self.session_store.list(include_archived=True):
            marker = "●" if metadata.session_id == self.current_session_id else "○"
            title = metadata.title or "未命名会话"
            archived = " · 已归档" if metadata.archived else ""
            lines.append(f"{marker} {title}{archived}\n  {metadata.session_id}")
        return "\n\n".join(lines) or "暂无会话。"

    def _current_session_title(self) -> str:
        for metadata in self.session_store.list(include_archived=True):
            if metadata.session_id == self.current_session_id:
                return metadata.title or "未命名会话"
        return "未选择会话"


def run_tui(app: CodingAgentTui) -> int:
    result = app.run()
    return 0 if result is None else result
