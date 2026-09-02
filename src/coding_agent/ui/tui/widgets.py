"""Compact visual components for the Textual workbench."""

from __future__ import annotations

from enum import StrEnum

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Collapsible, Markdown, Static, TextArea

from coding_agent.interaction.types import InteractionKind, InteractionRequest
from coding_agent.ui.tui.view_model import (
    TimelineItem,
    TimelineKind,
    ToolActivityGroup,
    WorkbenchState,
)


class BottomSurfaceMode(StrEnum):
    NONE = "none"
    PLAN = "plan"
    CONTEXT = "context"
    SESSIONS = "sessions"
    HELP = "help"
    COMMANDS = "commands"
    INTERACTION = "interaction"
    RESUME = "resume"


class ComposerTextArea(TextArea):
    """Task composer with shell-like submit and explicit multiline input."""

    BINDINGS = [
        Binding("enter", "submit", show=False, priority=True),
        Binding("ctrl+enter", "insert_newline", show=False, priority=True),
    ]

    class Submitted(Message):
        def __init__(self, composer: ComposerTextArea) -> None:
            super().__init__()
            self.composer = composer

        @property
        def control(self) -> ComposerTextArea:
            return self.composer

    def action_submit(self) -> None:
        self.post_message(self.Submitted(self))

    def action_insert_newline(self) -> None:
        self.insert("\n")

    def resize_for_content(self) -> None:
        visual_rows = self.text.count("\n") + 1
        self.styles.height = max(3, min(7, visual_rows + 2))


class InteractionResponseTextArea(TextArea):
    """Inline interaction input with the same submit convention as Composer."""

    BINDINGS = [
        Binding("enter", "submit", show=False, priority=True),
        Binding("ctrl+enter", "insert_newline", show=False, priority=True),
    ]

    class Submitted(Message):
        def __init__(self, response: InteractionResponseTextArea) -> None:
            super().__init__()
            self.response = response

        @property
        def control(self) -> InteractionResponseTextArea:
            return self.response

    def action_submit(self) -> None:
        self.post_message(self.Submitted(self))

    def action_insert_newline(self) -> None:
        self.insert("\n")


class _TimelineHistory(Vertical):
    def __init__(self, entries=(), *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.entries = entries

    def compose(self) -> ComposeResult:
        for entry in self.entries:
            with _TimelineEntry(classes="timeline-entry"):
                if isinstance(entry, ToolActivityGroup):
                    yield Collapsible(
                        Static(
                            entry.details or "暂无可显示的活动摘要。",
                            classes="tool-details",
                            markup=False,
                        ),
                        title=entry.title,
                        collapsed=not entry.expanded,
                        id=f"tool-{_safe_id(entry.key)}",
                        classes=f"tool-group {entry.status}",
                    )
                else:
                    yield from self._compose_item(entry)

    def update_entries(self, entries) -> None:
        if entries == self.entries:
            return
        self.entries = entries
        self.refresh(recompose=True)

    def _compose_item(self, item: TimelineItem) -> ComposeResult:
        classes = f"message {item.kind.value}-message {item.status}"
        if item.kind in {TimelineKind.USER, TimelineKind.ASSISTANT}:
            with Vertical(classes=classes):
                yield Static(item.title, classes="message-label")
                if item.kind is TimelineKind.ASSISTANT:
                    yield Markdown(item.body, classes="message-markdown")
                else:
                    yield Static(item.body, classes="message-body")
        else:
            yield Static(f"{item.title}\n{item.body}".rstrip(), classes=classes)


class _TimelineEntry(Vertical):
    """A stable selection boundary for entries replaced during recomposition."""

    ALLOW_SELECT = False


class _LiveDraft(Vertical):
    def __init__(self, text: str = "", reasoning: str = "", *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.text = text
        self.reasoning = reasoning

    def compose(self) -> ComposeResult:
        if self.reasoning:
            yield Static(
                "正在分析任务与下一步操作…",
                classes="reasoning-status running",
            )
        if self.text:
            with Vertical(id="draft", classes="message assistant-message running"):
                yield Static("助手 · 正在回复", classes="message-label")
                yield Markdown(self.text, classes="message-markdown")

    def update_draft(self, text: str, reasoning: str) -> None:
        if text == self.text and reasoning == self.reasoning:
            return
        self.text = text
        self.reasoning = reasoning
        self.refresh(recompose=True)


class TimelineView(VerticalScroll):
    """Stable history plus an independently updated live response."""

    def __init__(self, *, id: str | None = None, classes: str | None = None) -> None:
        super().__init__(id=id, classes=classes)
        self.state = WorkbenchState()
        self.has_new_content = False
        self._following_latest = True

    def compose(self) -> ComposeResult:
        yield Static(
            "输入任务后，计划、执行与验证进展会在这里连续显示。",
            id="timeline-empty",
            classes="empty-state",
        )
        yield _TimelineHistory(self.state.timeline, id="timeline-history")
        yield _LiveDraft(
            self.state.draft_text,
            self.state.draft_reasoning,
            id="timeline-live",
        )

    def on_mount(self) -> None:
        self.anchor()
        self._update_children()

    def update_state(self, state: WorkbenchState) -> None:
        changed = state != self.state
        self.state = state
        if changed:
            self.has_new_content = not self._following_latest
        if self.is_mounted:
            self._update_children()

    def _update_children(self) -> None:
        self.query_one("#timeline-empty").display = not (
            self.state.timeline or self.state.draft_text or self.state.draft_reasoning
        )
        self.query_one("#timeline-history", _TimelineHistory).update_entries(self.state.timeline)
        self.query_one("#timeline-live", _LiveDraft).update_draft(
            self.state.draft_text,
            self.state.draft_reasoning,
        )

    def jump_to_latest(self) -> None:
        self.has_new_content = False
        self.anchor()

    def anchor(self, anchor: bool = True) -> None:
        super().anchor(anchor)
        self._following_latest = anchor
        if anchor:
            self.has_new_content = False

    def release_anchor(self) -> None:
        super().release_anchor()
        self._following_latest = False

    def watch_scroll_y(self, old_value: float, new_value: float) -> None:
        super().watch_scroll_y(old_value, new_value)
        if self.is_vertical_scroll_end:
            self._following_latest = True
            self.has_new_content = False


_CHOICE_LABELS = {
    "allow_once": "仅允许本次",
    "allow_for_run": "本轮持续允许",
    "approve": "批准计划",
    "modify": "修改计划",
    "deny": "拒绝",
    "cancel": "取消",
    "respond": "输入其他要求",
}


class InlineInteractionPanel(VerticalScroll):
    """Bottom-sheet interaction that preserves the composer draft."""

    def __init__(self, *, id: str | None = None, classes: str | None = None) -> None:
        super().__init__(id=id, classes=classes)
        self.request: InteractionRequest | None = None
        self.editing_response = False

    def compose(self) -> ComposeResult:
        request = self.request
        title = (
            "需要确认"
            if request is None
            else {
                InteractionKind.PERMISSION: "需要权限确认",
                InteractionKind.PLAN_APPROVAL: "请审阅计划",
                InteractionKind.ASK_USER: "需要你的回答",
            }[request.kind]
        )
        yield Static(title, id="interaction-title", classes="surface-title")
        yield Static(
            "" if request is None else request.body,
            id="interaction-summary",
            classes="surface-body",
        )
        response = InteractionResponseTextArea(
            id="interaction-response",
            placeholder=(
                "输入修改意见，Enter 提交，Ctrl+Enter 换行"
                if request is not None and request.kind is InteractionKind.PLAN_APPROVAL
                else "输入其他要求或补充说明，Enter 提交，Ctrl+Enter 换行"
            ),
            show_line_numbers=False,
        )
        response.display = (
            request is not None
            and request.kind in {InteractionKind.ASK_USER, InteractionKind.PLAN_APPROVAL}
            and self.editing_response
        )
        choices = _interaction_choices(request)
        with VerticalScroll(id="interaction-options"):
            for index, choice in enumerate(choices):
                yield _choice_button(choice, index, request, self.editing_response)
        if request is not None and request.kind in {
            InteractionKind.PLAN_APPROVAL,
            InteractionKind.ASK_USER,
        }:
            yield Static(
                (
                    "批准后开始执行；如需调整，请选择“拒绝该计划，输入其他要求”。"
                    if request.kind is InteractionKind.PLAN_APPROVAL
                    else "可选择下面的建议，或选择“输入其他要求”后补充说明。"
                ),
                id="interaction-hint",
            )
        yield response

    def show_request(self, request: InteractionRequest) -> None:
        self.request = InteractionRequest.from_dict(request.to_dict())
        self.editing_response = False
        self.display = True
        self.refresh(recompose=True)

    def begin_response(self) -> None:
        if self.request is None or self.request.kind not in {
            InteractionKind.PLAN_APPROVAL,
            InteractionKind.ASK_USER,
        }:
            return
        self.editing_response = True
        self.refresh(recompose=True)

    def clear_request(self) -> None:
        self.request = None
        self.editing_response = False
        self.display = False


def _interaction_choices(request: InteractionRequest | None) -> tuple[str, ...]:
    if request is None:
        return ()
    if request.kind is InteractionKind.ASK_USER:
        controls = {"allow_once", "allow_for_run", "approve", "modify", "deny", "cancel"}
        choices = [choice for choice in request.options if choice not in controls]
        return (*choices, "respond")
    if request.kind is InteractionKind.PLAN_APPROVAL:
        return tuple(choice for choice in ("approve", "modify") if choice in request.options)
    return tuple(choice for choice in request.options if choice != "cancel")


def _choice_variant(
    choice: str,
    _request: InteractionRequest | None,
) -> str:
    return "default"


def _choice_button(
    choice: str,
    index: int,
    request: InteractionRequest | None,
    editing_response: bool,
) -> Button:
    return Button(
        _choice_label(choice, index, request, editing_response),
        id=(f"choice-{choice}" if choice in _CHOICE_LABELS else f"choice-option-{index}"),
        name=choice,
        variant=_choice_variant(choice, request),
        classes=_choice_classes(choice, request),
    )


def _choice_label(
    choice: str,
    index: int,
    request: InteractionRequest | None,
    editing_response: bool,
) -> str:
    if choice == "modify":
        return (
            "提交修改要求\n使用上方输入框中的具体说明"
            if editing_response
            else "拒绝该计划，输入其他要求\n说明需要补充、删除或调整的内容"
        )
    if choice == "approve":
        return "批准计划\n按当前步骤开始执行"
    if choice == "deny":
        return (
            "拒绝\n不执行本次操作"
            if request is not None and request.kind is InteractionKind.PERMISSION
            else "拒绝计划\n不采用当前方案"
        )
    if choice == "respond":
        return (
            "提交其他要求\n发送上方输入框中的内容"
            if editing_response
            else "输入其他要求\n补充未列出的选择或具体说明"
        )
    if choice == "cancel":
        return (
            "拒绝回答\n停止等待当前问题"
            if request is not None and request.kind is InteractionKind.ASK_USER
            else "取消\n暂不继续当前确认"
        )
    if choice in _CHOICE_LABELS:
        return _CHOICE_LABELS[choice]
    title, description = _split_option(choice)
    prefix = f"{index + 1}. {title}"
    return f"{prefix}\n{description}" if description else prefix


def _split_option(value: str) -> tuple[str, str]:
    normalized = " ".join(value.split())
    for separator in ("：", ": ", " — ", " - "):
        if separator in normalized:
            title, description = normalized.split(separator, 1)
            if title.strip() and description.strip():
                return title.strip(), description.strip()
    return normalized, ""


def _choice_classes(
    choice: str,
    request: InteractionRequest | None,
) -> str:
    classes = ["interaction-choice"]
    if request is not None and choice in request.options and choice not in _CHOICE_LABELS:
        classes.append("interaction-option")
    if choice == "approve":
        classes.append("interaction-approve")
    if choice in {"modify", "respond"}:
        classes.append("interaction-freeform")
    if request is not None and request.kind is InteractionKind.PERMISSION:
        classes.append("permission-choice")
    return " ".join(classes)


def _safe_id(value: str) -> str:
    return "".join(
        character if character.isalnum() or character in "_-" else "-" for character in value
    )
