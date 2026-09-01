"""Startup-only session picker for the Textual workbench."""

from __future__ import annotations

from collections.abc import Iterable

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static

from coding_agent.persistence.types import SessionMetadata

SessionSelection = tuple[str, str | None]


class SessionPickerScreen(ModalScreen[SessionSelection]):
    """Require an explicit new/resume decision when history exists."""

    BINDINGS = [Binding("escape", "cancel", "取消")]

    def __init__(self, sessions: Iterable[SessionMetadata]) -> None:
        super().__init__()
        self._sessions = tuple(sessions)
        self.session_ids = tuple(metadata.session_id for metadata in self._sessions)

    def compose(self) -> ComposeResult:
        with Container(classes="modal-card session-picker"):
            yield Label("选择会话", classes="modal-title")
            yield Static("创建新会话，或恢复这个项目中的历史会话。", classes="modal-summary")
            with VerticalScroll(classes="session-list"):
                yield Button(
                    "新建会话\n从空白上下文开始",
                    id="new-session",
                    classes="session-choice",
                    variant="primary",
                )
                for metadata in self._sessions:
                    title = metadata.title or "未命名会话"
                    archived = " · 已归档" if metadata.archived else ""
                    yield Button(
                        f"{title}{archived}\n{metadata.session_id}",
                        id=f"resume-{metadata.session_id}",
                        classes="session-choice",
                        disabled=metadata.archived,
                    )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id or ""
        if button_id == "new-session":
            self.dismiss(("new", None))
        elif button_id.startswith("resume-"):
            self.dismiss(("resume", button_id.removeprefix("resume-")))

    def action_cancel(self) -> None:
        self.dismiss(("cancel", None))
