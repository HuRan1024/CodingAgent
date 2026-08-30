"""Consistent visual components for the Textual workbench."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Collapsible, Static

from coding_agent.ui.tui.view_model import TimelineKind, WorkbenchState


class StatusBar(Static):
    def update_status(
        self,
        *,
        project: str,
        session: str | None,
        model: str,
        permission_mode: str,
        state: WorkbenchState,
    ) -> None:
        session_label = session[:8] if session else "select session"
        context_chars = state.context.get("estimated_chars", 0)
        self.update(
            "  ".join(
                (
                    f"Project {project}",
                    f"Session {session_label}",
                    f"Model {model}",
                    f"Mode {permission_mode}",
                    f"State {state.task_status}",
                    f"Context {context_chars} chars",
                )
            )
        )


class TimelineView(VerticalScroll):
    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.state = WorkbenchState()

    def compose(self) -> ComposeResult:
        if not self.state.timeline and not self.state.draft_text and not self.state.draft_reasoning:
            yield Static(
                "Start a task to build a visible plan–execute–verify timeline.",
                classes="empty-state",
            )
            return
        for item in self.state.timeline:
            if item.kind is TimelineKind.TOOL:
                detail = item.details or "No additional tool details."
                yield Collapsible(
                    Static(detail, classes="tool-details"),
                    title=f"{item.title} · {item.status}",
                    collapsed=not item.expanded,
                    id=f"tool-{_safe_id(item.key)}",
                    classes=f"timeline-card tool-card {item.status}",
                )
                continue
            yield Static(
                f"{item.title}\n{item.body}".rstrip(),
                classes=f"timeline-card {item.kind.value}-card {item.status}",
            )
            if item.reasoning:
                yield Collapsible(
                    Static(item.reasoning),
                    title="Reasoning",
                    collapsed=True,
                    id=f"reasoning-{_safe_id(item.key)}",
                    classes="timeline-card reasoning-card",
                )
        if self.state.draft_reasoning:
            yield Collapsible(
                Static(self.state.draft_reasoning),
                title="Reasoning · live",
                collapsed=True,
                classes="timeline-card reasoning-card running",
            )
        if self.state.draft_text:
            yield Static(
                f"Assistant · live\n{self.state.draft_text}",
                id="draft",
                classes="timeline-card assistant-card running",
            )

    def update_state(self, state: WorkbenchState) -> None:
        self.state = state
        self.refresh(recompose=True)


def _safe_id(value: str) -> str:
    return "".join(
        character if character.isalnum() or character in "_-" else "-" for character in value
    )
