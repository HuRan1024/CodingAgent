"""Modal screens for safe session and interaction decisions."""

from __future__ import annotations

from collections.abc import Iterable

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static, TextArea

from coding_agent.interaction.types import InteractionDecision, InteractionKind, InteractionRequest
from coding_agent.persistence.types import SessionMetadata

SessionSelection = tuple[str, str | None]

_CHOICE_LABELS = {
    "allow_once": "Allow once",
    "allow_for_run": "Allow for this run",
    "approve": "Approve plan",
    "modify": "Request changes",
    "deny": "Deny",
    "cancel": "Cancel",
    "respond": "Send response",
}


class SessionPickerScreen(ModalScreen[SessionSelection]):
    """Require an explicit new/resume decision when history exists."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, sessions: Iterable[SessionMetadata]) -> None:
        super().__init__()
        self._sessions = tuple(sessions)
        self.session_ids = tuple(metadata.session_id for metadata in self._sessions)

    def compose(self) -> ComposeResult:
        with Container(classes="modal-card session-picker"):
            yield Label("Choose a session", classes="modal-title")
            yield Static(
                "Start clean or resume an existing project session.",
                classes="modal-summary",
            )
            yield Button("New session", id="new-session", variant="primary")
            with VerticalScroll(classes="session-list"):
                for metadata in self._sessions:
                    title = metadata.title or "Untitled session"
                    archived = " · archived" if metadata.archived else ""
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


class PanelScreen(ModalScreen[None]):
    """Expose workbench side panels when the terminal is narrow."""

    BINDINGS = [Binding("escape", "close", "Close", priority=True)]

    def __init__(self, *, plan: str, context: str, session: str) -> None:
        super().__init__()
        self._plan = plan
        self._context = context
        self._session = session

    def compose(self) -> ComposeResult:
        with Container(classes="modal-card panel-modal"):
            yield Label("Workbench panels", classes="modal-title")
            yield Static(
                "\n\n".join(
                    (
                        f"Plan\n{self._plan}",
                        f"Context\n{self._context}",
                        f"Session\n{self._session}",
                    )
                ),
                classes="modal-summary",
            )

    def action_close(self) -> None:
        self.dismiss(None)


class InteractionScreen(ModalScreen[InteractionDecision]):
    """Show only decision-relevant interaction details and safe choices."""

    BINDINGS = [Binding("escape", "cancel", "Cancel", priority=True)]

    def __init__(self, request: InteractionRequest) -> None:
        super().__init__()
        if not isinstance(request, InteractionRequest):
            raise TypeError("request must be InteractionRequest")
        self.request = InteractionRequest.from_dict(request.to_dict())

    def compose(self) -> ComposeResult:
        title = {
            InteractionKind.PERMISSION: "Permission required",
            InteractionKind.PLAN_APPROVAL: "Review plan",
            InteractionKind.ASK_USER: "Agent question",
        }[self.request.kind]
        with Container(classes="modal-card interaction-card"):
            yield Label(title, classes="modal-title")
            yield Static(self.request.body, id="interaction-summary", classes="modal-summary")
            if self.request.kind in {
                InteractionKind.PLAN_APPROVAL,
                InteractionKind.ASK_USER,
            }:
                yield TextArea(
                    id="interaction-response",
                    classes="modal-response",
                    placeholder="Optional response or requested changes",
                    show_line_numbers=False,
                )
            choices = self.request.options or ["respond", "cancel"]
            with Horizontal(classes="modal-actions"):
                for choice in choices:
                    variant = (
                        "primary"
                        if choice in {"allow_once", "approve", "respond"}
                        else "error"
                        if choice in {"deny", "cancel"}
                        else "default"
                    )
                    yield Button(
                        _CHOICE_LABELS.get(choice, choice.replace("_", " ").title()),
                        id=f"choice-{choice}",
                        name=choice,
                        variant=variant,
                    )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        choice = event.button.name
        if not choice:
            return
        response = None
        if self.request.kind in {
            InteractionKind.PLAN_APPROVAL,
            InteractionKind.ASK_USER,
        }:
            response_widget = self.query_one("#interaction-response", TextArea)
            if response_widget.text.strip():
                response = response_widget.text.strip()
        self.dismiss(
            InteractionDecision(
                request_id=self.request.request_id,
                choice=choice,
                response=response,
            )
        )

    def action_cancel(self) -> None:
        self.dismiss(
            InteractionDecision(
                request_id=self.request.request_id,
                choice="cancel",
            )
        )
