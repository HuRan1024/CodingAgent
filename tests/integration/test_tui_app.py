from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import patch

from textual import events
from textual.geometry import Offset
from textual.widgets import Button, Collapsible, Markdown, OptionList, Static, TextArea

from coding_agent.agent.controller import TaskReport
from coding_agent.agent.termination import TerminationReason
from coding_agent.application.runner import ApplicationRunner
from coding_agent.cancellation import CancellationToken
from coding_agent.commands import SLASH_COMMANDS
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import InteractionKind, InteractionRequest, PermissionMode
from coding_agent.models.streaming import text_delta
from coding_agent.models.types import AgentPhase, Message, MessageRole, ToolCall
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.persistence.store import SessionStore
from coding_agent.session import ActiveTaskCheckpoint, SessionState
from coding_agent.tools.base import ToolResult
from coding_agent.ui.tui.app import CodingAgentTui
from coding_agent.ui.tui.screens import SessionPickerScreen
from coding_agent.ui.tui.view_model import (
    TimelineItem,
    TimelineKind,
    ToolActivityGroup,
    ToolActivityItem,
    WorkbenchState,
)
from coding_agent.ui.tui.widgets import (
    BottomSurfaceMode,
    ComposerTextArea,
    InteractionResponseTextArea,
)


class ImmediateController:
    event_sink = None

    def __init__(self) -> None:
        self.tasks: list[str] = []

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.token = token

    def run_task(self, task: str) -> TaskReport:
        self.tasks.append(task)
        assert self.event_sink is not None
        self.event_sink.emit(AgentEvent.now(EventKind.TASK_STARTED, session_id=None))
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.MODEL_STREAM_EVENT,
                session_id=None,
                data=text_delta("streamed response").to_dict(),
            )
        )
        self.event_sink.emit(AgentEvent.now(EventKind.MODEL_CALL_COMPLETED, session_id=None))
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.TASK_TERMINATED,
                session_id=None,
                data={"reason": "assistant_response", "succeeded": False, "iterations": 1},
            )
        )
        return TaskReport(
            stop_reason=TerminationReason.ASSISTANT_RESPONSE,
            iterations=1,
            final_text="streamed response",
        )


class AskingController:
    event_sink = None

    def __init__(self, broker: InteractionBroker) -> None:
        self.broker = broker
        self.decisions: list[str] = []

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.token = token

    def run_task(self, task: str) -> TaskReport:
        assert self.event_sink is not None
        self.event_sink.emit(AgentEvent.now(EventKind.TASK_STARTED, session_id=None))
        request = InteractionRequest.new(
            session_id=self.broker.session_id,
            kind=InteractionKind.PERMISSION,
            body="Run command: python -m pytest focused.py",
            options=["allow_once", "allow_for_run", "deny"],
        )
        decision = self.broker.request(request)
        self.decisions.append(decision.choice)
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.TASK_TERMINATED,
                session_id=None,
                data={"reason": "user_cancelled", "succeeded": False, "iterations": 1},
            )
        )
        return TaskReport(stop_reason=TerminationReason.USER_CANCELLED, iterations=1)


class AskOptionsController:
    event_sink = None

    def __init__(self, broker: InteractionBroker) -> None:
        self.broker = broker

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.token = token

    def run_task(self, task: str) -> TaskReport:
        assert self.event_sink is not None
        self.event_sink.emit(AgentEvent.now(EventKind.TASK_STARTED, session_id=None))
        request = InteractionRequest.new(
            session_id=self.broker.session_id,
            kind=InteractionKind.ASK_USER,
            body="关于 2048 项目的实现形式和技术栈，你想要哪一种？",
            options=[
                "网页游戏：使用 HTML、CSS 和 JavaScript，浏览器直接打开即可运行",
                "终端游戏：使用 Python curses，在终端中通过方向键操作",
                "桌面应用：使用 Python tkinter，提供独立窗口和图形界面",
            ],
        )
        self.broker.request(request)
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.TASK_TERMINATED,
                session_id=None,
                data={"reason": "user_cancelled", "succeeded": False, "iterations": 1},
            )
        )
        return TaskReport(stop_reason=TerminationReason.USER_CANCELLED, iterations=1)


class PlanApprovalController:
    event_sink = None

    def __init__(self, broker: InteractionBroker) -> None:
        self.broker = broker

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.token = token

    def run_task(self, task: str) -> TaskReport:
        assert self.event_sink is not None
        self.event_sink.emit(AgentEvent.now(EventKind.TASK_STARTED, session_id=None))
        request = InteractionRequest.new(
            session_id=self.broker.session_id,
            kind=InteractionKind.PLAN_APPROVAL,
            body=(
                "计划版本：1\n是否批准以下计划？\n"
                "1. 新建 danmaku-dodge 项目目录并搭建 HTML、CSS 与 JavaScript 工程骨架\n"
                "2. 实现玩家移动、碰撞检测、生命值和分数统计等游戏核心状态\n"
                "3. 实现多种弹幕生成模式、难度递增规则和可预测的刷新循环\n"
                "4. 编写开始、暂停、重新开始以及键盘和触屏交互界面\n"
                "5. 完善视觉层级、动画反馈、响应式布局和无障碍提示\n"
                "6. 增加本地最高分、设置保存以及静音选项\n"
                "7. 运行脚本语法、页面结构和关键游戏流程的定向验证\n"
                "8. 最终验收：确认弹幕躲避游戏完整可运行并汇总已知限制"
            ),
            options=["approve", "modify", "deny", "cancel"],
        )
        self.broker.request(request)
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.TASK_TERMINATED,
                session_id=None,
                data={"reason": "user_cancelled", "succeeded": False, "iterations": 1},
            )
        )
        return TaskReport(stop_reason=TerminationReason.USER_CANCELLED, iterations=1)


class BlockingController:
    event_sink = None

    def __init__(self) -> None:
        self.token: CancellationToken | None = None

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.token = token

    def run_task(self, task: str) -> TaskReport:
        assert self.token is not None
        assert self.event_sink is not None
        self.event_sink.emit(AgentEvent.now(EventKind.TASK_STARTED, session_id=None))
        while not self.token.cancelled:
            time.sleep(0.005)
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.TASK_TERMINATED,
                session_id=None,
                data={"reason": "user_cancelled", "succeeded": False, "iterations": 0},
            )
        )
        return TaskReport(stop_reason=TerminationReason.USER_CANCELLED, iterations=0)


def _store(tmp_path: Path) -> tuple[SessionStore, SessionState]:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    return store, store.create(title="Current").state


def _runner_factory(store: SessionStore, controllers: list[object]):
    def factory(state: SessionState) -> ApplicationRunner:
        broker = InteractionBroker(store.journal(state.session_id), session_id=state.session_id)
        controller = controllers.pop(0) if controllers else ImmediateController()
        if controller is AskingController:
            controller = AskingController(broker)
        if controller is AskOptionsController:
            controller = AskOptionsController(broker)
        if controller is PlanApprovalController:
            controller = PlanApprovalController(broker)
        return ApplicationRunner(
            controller=controller,  # type: ignore[arg-type]
            state=state,
            session_store=store,
            interaction_broker=broker,
        )

    return factory


def _app(
    store: SessionStore,
    state: SessionState | None,
    controllers: list[object] | None = None,
) -> CodingAgentTui:
    return CodingAgentTui(
        session_store=store,
        runner_factory=_runner_factory(store, controllers or []),
        initial_state=state,
        project_name=store.workspace_root.name,
        model_name="deepseek-v4-flash",
        permission_mode=PermissionMode.PLAN,
    )


async def _check_single_column_layout(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)

    async with app.run_test(size=(140, 36)):
        assert app.query_one("#header", Static)
        assert app.query_one("#timeline")
        assert app.query_one("#composer", ComposerTextArea)
        assert app.query_one("#bottom-shell")
        assert not list(app.query("#sidebar"))
        assert app.query_one("#main-column").styles.max_width.value == 100


def test_tui_uses_centered_single_column_layout(tmp_path: Path) -> None:
    asyncio.run(_check_single_column_layout(tmp_path))


async def _check_interrupted_session_offers_one_click_resume(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    state.messages.append(Message(role=MessageRole.USER, content="实现一个完整的 2048 网页游戏"))
    state.active_task_start_index = 0
    state.active_checkpoint = ActiveTaskCheckpoint(
        original_request="实现一个完整的 2048 网页游戏",
        phase=AgentPhase.EXECUTING,
        compacted_through_message_index=1,
        compaction_count=1,
        next_action="继续实现游戏逻辑",
    )
    controller = ImmediateController()
    app = _app(store, state, [controller])

    async with app.run_test(size=(120, 38)) as pilot:
        assert app.bottom_surface_mode is BottomSurfaceMode.RESUME
        assert app.query_one("#resume-surface").display is True
        resume_button = app.query_one("#resume-task", Button)
        resume_button.scroll_visible()
        await pilot.pause()
        assert resume_button.region.height > 0, resume_button.region
        assert resume_button.content_region.height > 0, resume_button.content_region
        assert resume_button.region.y < 38, resume_button.region
        end_button = app.query_one("#end-resume-task", Button)
        assert end_button.content_region.height > 0, end_button.content_region
        assert await pilot.click("#resume-task") is True
        await pilot.pause(0.2)
        assert app.bottom_surface_mode is BottomSurfaceMode.NONE
        assert controller.tasks == ["继续"]
        assert any(
            item.body == "继续"
            for item in app.workbench_state.timeline
            if isinstance(item, TimelineItem)
        )


def test_interrupted_session_offers_one_click_resume(tmp_path: Path) -> None:
    asyncio.run(_check_interrupted_session_offers_one_click_resume(tmp_path))


async def _check_enter_and_ctrl_enter(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state, [ImmediateController()])

    async with app.run_test(size=(100, 32)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("first line")
        composer.move_cursor((0, len(composer.text)))
        composer.focus()
        await pilot.press("ctrl+enter")
        await pilot.pause()

        assert composer.text == "first line\n"
        assert not app.workbench_state.timeline

        composer.insert("second line")
        await pilot.press("enter")
        await pilot.pause(0.2)

        assert app.workbench_state.timeline[-1].body == "streamed response"
        assert composer.text == ""


def test_enter_submits_and_ctrl_enter_inserts_newline(tmp_path: Path) -> None:
    asyncio.run(_check_enter_and_ctrl_enter(tmp_path))


async def _check_commands_and_help_surface(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)

    async with app.run_test(size=(100, 34)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("/")
        composer.focus()
        await pilot.pause()

        command_panel = app.query_one("#command-panel", OptionList)
        assert command_panel.display is True
        assert len(command_panel.options) == len(SLASH_COMMANDS)

        for _ in range(8):
            await pilot.press("down")
        await pilot.pause()

        assert command_panel.highlighted == 8
        assert command_panel.scroll_y > 0

        composer.load_text("/re")
        await pilot.pause()
        assert len(command_panel.options) == 2
        assert "/resume" in str(command_panel.get_option_at_index(0).prompt)
        assert "恢复项目中的会话" in str(command_panel.get_option_at_index(0).prompt)

        await pilot.press("tab")
        assert composer.text == "/resume "

        composer.load_text("/help")
        await pilot.press("enter")
        await pilot.pause()

        assert app.bottom_surface_mode is BottomSurfaceMode.HELP
        assert app.query_one("#help-surface").display is True
        assert app.query_one("#composer").region.y < app.query_one("#help-surface").region.y


def test_slash_filter_completion_and_help_render_below_composer(tmp_path: Path) -> None:
    asyncio.run(_check_commands_and_help_surface(tmp_path))


async def _check_busy_composer_and_working(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    controller = BlockingController()
    app = _app(store, state, [controller])

    async with app.run_test(size=(100, 32)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("long task")
        composer.focus()
        await pilot.press("enter")
        await pilot.pause(0.08)

        assert app.query_one("#working-indicator").display is True
        assert "正在处理" in str(app.query_one("#working-indicator", Static).render())
        assert composer.disabled is False

        composer.load_text("draft for later")
        await pilot.press("enter")
        await pilot.pause()
        assert composer.text == "draft for later"

        await pilot.press("ctrl+c")
        await pilot.pause(0.12)
        assert controller.token is not None and controller.token.cancelled is True


def test_busy_composer_keeps_draft_and_shows_working_state(tmp_path: Path) -> None:
    asyncio.run(_check_busy_composer_and_working(tmp_path))


async def _check_tool_group_rendering(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)

    async with app.run_test(size=(100, 32)) as pilot:
        app.workbench_state = WorkbenchState(
            timeline=(
                TimelineItem(
                    key="answer",
                    kind=TimelineKind.ASSISTANT,
                    title="Assistant",
                    body="**final answer**",
                    reasoning="private reasoning",
                    status="completed",
                ),
                ToolActivityGroup(
                    key="tools-1",
                    items=(
                        ToolActivityItem(
                            call_id="call-1",
                            tool_name="run_command",
                            summary="运行命令",
                            status="succeeded",
                            details="退出码 0 · 0.2s",
                        ),
                    ),
                ),
            ),
            draft_reasoning="private live reasoning",
        )
        app._render_state()
        await pilot.pause()

        assert len(app.query(".reasoning-block")) == 0
        reasoning_status = app.query_one(".reasoning-status", Static)
        assert "正在分析任务与下一步操作" in str(reasoning_status.render())
        assert "private" not in str(reasoning_status.render())
        tool_group = app.query_one("#tool-tools-1", Collapsible)
        assert tool_group.collapsed is True
        assert "运行 1 条命令" in tool_group.title


def test_timeline_uses_markdown_and_collapsed_tool_groups(tmp_path: Path) -> None:
    asyncio.run(_check_tool_group_rendering(tmp_path))


async def _check_inline_permission(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state, [AskingController])

    async with app.run_test(size=(100, 34)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("ask before running")
        composer.focus()
        await pilot.press("enter")
        await pilot.pause(0.15)

        assert len(app.screen_stack) == 1
        assert app.query_one("#interaction-panel").display is True
        assert "python -m pytest focused.py" in str(
            app.query_one("#interaction-summary", Static).render()
        )
        permission_labels = {
            "#choice-allow_once": "仅允许本次",
            "#choice-allow_for_run": "本轮持续允许",
            "#choice-deny": "拒绝",
        }
        for selector, label in permission_labels.items():
            button = app.query_one(selector, Button)
            assert label in str(button.render())
            assert button.content_region.height >= 1
        await pilot.click("#choice-deny")
        await pilot.pause(0.15)

        assert app.last_interaction_choice == "deny"
        assert app.query_one("#interaction-panel").display is False


def test_permission_is_inline_and_records_explicit_decision(tmp_path: Path) -> None:
    asyncio.run(_check_inline_permission(tmp_path))


async def _check_footer_uses_token_context_statistics(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)

    async with app.run_test(size=(100, 30)) as pilot:
        app.apply_agent_event(
            AgentEvent.now(
                EventKind.CONTEXT_BUILT,
                session_id=state.session_id,
                data={
                    "estimated_tokens": 321,
                    "budget_tokens": 8_192,
                    "exhausted": False,
                },
            )
        )
        await pilot.pause()

        footer = str(app.query_one("#footer", Static).render())
        assert "上下文 321 tokens" in footer
        assert "上下文 0 字符" not in footer


def test_footer_displays_token_context_instead_of_zero_chars(tmp_path: Path) -> None:
    asyncio.run(_check_footer_uses_token_context_statistics(tmp_path))


async def _check_ask_user_options_and_enter_response(tmp_path: Path) -> None:
    option_root = tmp_path / "option"
    option_root.mkdir()
    first_store, first_state = _store(option_root)
    first_app = _app(first_store, first_state, [AskOptionsController])

    async with first_app.run_test(size=(100, 34)) as pilot:
        composer = first_app.query_one("#composer", TextArea)
        composer.load_text("创建一个 2048 游戏")
        composer.focus()
        await pilot.press("enter")
        await pilot.pause(0.15)

        assert first_app.query_one("#interaction-panel").display is True
        first_option = first_app.query_one("#choice-option-0", Button)
        second_option = first_app.query_one("#choice-option-1", Button)
        third_option = first_app.query_one("#choice-option-2", Button)
        other = first_app.query_one("#choice-respond", Button)
        assert "网页游戏" in str(first_option.render())
        assert "浏览器直接打开即可运行" in str(first_option.render())
        assert first_option.region.y < second_option.region.y < third_option.region.y
        assert third_option.region.y < other.region.y
        assert first_option.region.height >= 3
        assert "输入其他要求" in str(other.render())
        assert len(first_app.query("#choice-cancel")) == 0
        assert first_app.query_one("#interaction-response").display is False
        assert "其他要求" in str(first_app.query_one("#interaction-hint", Static).render())
        await pilot.click("#choice-option-0")
        await pilot.pause(0.15)
        assert first_app.last_interaction_choice == (
            "网页游戏：使用 HTML、CSS 和 JavaScript，浏览器直接打开即可运行"
        )

    response_root = tmp_path / "response"
    response_root.mkdir()
    second_store, second_state = _store(response_root)
    second_app = _app(second_store, second_state, [AskOptionsController])

    async with second_app.run_test(size=(100, 34)) as pilot:
        composer = second_app.query_one("#composer", TextArea)
        composer.load_text("创建一个 2048 游戏")
        composer.focus()
        await pilot.press("enter")
        await pilot.pause(0.15)

        other = second_app.query_one("#choice-respond", Button)
        other.scroll_visible(animate=False)
        await pilot.pause()
        await pilot.click(other)
        await pilot.pause()
        response = second_app.query_one("#interaction-response", InteractionResponseTextArea)
        assert response.display is True
        response.load_text("使用 Python 和 pygame")
        response.move_cursor((0, len(response.text)))
        response.focus()
        await pilot.press("enter")
        await pilot.pause(0.15)

        assert second_app.last_interaction_choice == "respond"
        assert second_app.query_one("#interaction-panel").display is False


def test_ask_user_shows_options_and_enter_submits_custom_response(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_ask_user_options_and_enter_response(tmp_path))


async def _check_restored_ask_user_prompt_is_visible_after_colon(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    state.messages.append(
        Message(
            role=MessageRole.ASSISTANT,
            content="好的，再确认一下功能范围：",
            tool_calls=[
                ToolCall(
                    id="ask-1",
                    name="ask_user",
                    arguments={
                        "question": "你希望包含哪些功能？",
                        "options": ["基础版", "完整版"],
                    },
                )
            ],
        )
    )
    app = _app(store, state)

    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        message = app.query_one(".assistant-message Markdown", Markdown)
        assert message.source == ("好的，再确认一下功能范围：\n\n你希望包含哪些功能？")


def test_restored_ask_user_prompt_remains_visible_in_assistant_message(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_restored_ask_user_prompt_is_visible_after_colon(tmp_path))


async def _check_restored_finish_report_is_visible_after_colon(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    state.messages.extend(
        [
            Message(
                role=MessageRole.ASSISTANT,
                content="任务总结：",
                tool_calls=[
                    ToolCall(
                        id="finish-1",
                        name="finish_task",
                        arguments={
                            "summary": "已完成网页游戏。",
                            "verification": "定向测试通过。",
                            "limitations": "未运行全量测试。",
                        },
                    )
                ],
            ),
            Message(
                role=MessageRole.TOOL,
                tool_call_id="finish-1",
                content=json.dumps(
                    ToolResult(
                        call_id="finish-1",
                        tool_name="finish_task",
                        success=True,
                        data={
                            "summary": "已完成网页游戏。",
                            "verification": "定向测试通过。",
                            "limitations": "未运行全量测试。",
                        },
                    ).to_dict()
                ),
            ),
        ]
    )
    app = _app(store, state)

    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        message = app.query_one(".assistant-message Markdown", Markdown)
        assert message.source == (
            "任务总结：\n\n已完成网页游戏。\n\n验证：定向测试通过。\n限制：未运行全量测试。"
        )


def test_restored_finish_report_remains_visible_in_assistant_message(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_restored_finish_report_is_visible_after_colon(tmp_path))


async def _check_plan_approval_actions_stay_visible(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state, [PlanApprovalController])

    async with app.run_test(size=(100, 34)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("创建一个 2048 游戏")
        composer.focus()
        await pilot.press("enter")
        await pilot.pause(0.15)

        panel = app.query_one("#interaction-panel")
        summary = app.query_one("#interaction-summary", Static)
        approve = app.query_one("#choice-approve", Button)
        modify = app.query_one("#choice-modify", Button)
        assert panel.display is True
        assert app.query_one("#interaction-response").display is False
        assert "8. 最终验收" in str(summary.render())
        assert summary.region.height > 7
        assert "批准计划" in str(approve.render())
        assert "拒绝该计划，输入其他要求" in str(modify.render())
        assert len(app.query("#choice-deny")) == 0
        assert len(app.query("#choice-cancel")) == 0
        assert approve.region.width < panel.region.width

        approve.scroll_visible(animate=False)
        await pilot.pause()
        assert approve.region.bottom <= panel.region.bottom

        await pilot.click("#choice-approve")
        await pilot.pause(0.15)
        assert app.last_interaction_choice == "approve"
        assert panel.display is False


def test_long_plan_keeps_chinese_approval_action_visible(tmp_path: Path) -> None:
    asyncio.run(_check_plan_approval_actions_stay_visible(tmp_path))


async def _check_session_picker_rows(tmp_path: Path) -> None:
    store, _ = _store(tmp_path)
    existing = store.create(title="Existing session")
    app = _app(store, None)

    async with app.run_test(size=(100, 30)) as pilot:
        assert isinstance(app.screen, SessionPickerScreen)
        assert existing.state.session_id in app.screen.session_ids
        rows = list(app.screen.query(".session-choice"))
        assert len(rows) >= 2
        assert len({row.region.height for row in rows}) == 1

        await pilot.click("#new-session")
        await pilot.pause()
        assert app.current_session_id not in {None, existing.state.session_id}


def test_new_session_matches_existing_session_row_size(tmp_path: Path) -> None:
    asyncio.run(_check_session_picker_rows(tmp_path))


async def _check_plan_strip_and_surface(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)

    async with app.run_test(size=(100, 32)) as pilot:
        app.apply_agent_event(
            AgentEvent.now(
                EventKind.PLAN_UPDATED,
                session_id=state.session_id,
                data={
                    "items": [
                        {
                            "id": "step-1",
                            "description": "读取项目",
                            "status": "completed",
                            "verification": "已读取",
                        },
                        {
                            "id": "step-2",
                            "description": "重构界面",
                            "status": "in_progress",
                            "verification": "Pilot",
                        },
                    ]
                },
            )
        )
        await pilot.pause()

        assert "计划 1/2 · 重构界面" in str(app.query_one("#plan-strip", Static).render())
        composer = app.query_one("#composer", TextArea)
        composer.load_text("/plan")
        composer.focus()
        await pilot.press("enter")
        await pilot.pause()

        assert app.bottom_surface_mode is BottomSurfaceMode.PLAN
        assert app.query_one("#plan-surface").display is True
        assert "读取项目" in str(app.query_one("#plan-content", Static).render())


def test_plan_stays_compact_until_explicitly_opened(tmp_path: Path) -> None:
    asyncio.run(_check_plan_strip_and_surface(tmp_path))


async def _check_plan_command_works_while_task_is_running(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    controller = BlockingController()
    app = _app(store, state, [controller])

    async with app.run_test(size=(100, 32)) as pilot:
        app.apply_agent_event(
            AgentEvent.now(
                EventKind.PLAN_UPDATED,
                session_id=state.session_id,
                data={
                    "items": [
                        {
                            "id": "step-1",
                            "description": "实现游戏核心逻辑",
                            "status": "in_progress",
                            "verification": "检查移动和合并规则",
                        }
                    ]
                },
            )
        )
        composer = app.query_one("#composer", TextArea)
        composer.load_text("创建 2048 游戏")
        composer.focus()
        await pilot.press("enter")
        await pilot.pause(0.08)
        assert app.runner is not None and app.runner.busy

        composer.load_text("/plan")
        await pilot.press("enter")
        await pilot.pause()

        assert app.bottom_surface_mode is BottomSurfaceMode.PLAN
        assert app.query_one("#plan-surface").display is True
        assert "实现游戏核心逻辑" in str(app.query_one("#plan-content", Static).render())

        await pilot.press("ctrl+c")
        await pilot.pause(0.12)


def test_plan_command_remains_available_while_task_is_running(tmp_path: Path) -> None:
    asyncio.run(_check_plan_command_works_while_task_is_running(tmp_path))


async def _check_smart_scroll_anchor(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)
    initial_items = tuple(
        TimelineItem(
            key=f"message-{index}",
            kind=TimelineKind.USER,
            title="你",
            body=f"long history line {index}\n" * 3,
            status="complete",
        )
        for index in range(18)
    )

    async with app.run_test(size=(90, 24)) as pilot:
        app.workbench_state = WorkbenchState(timeline=initial_items)
        app._render_state()
        await pilot.pause()
        timeline = app.query_one("#timeline")
        timeline.jump_to_latest()
        await pilot.pause()
        app.workbench_state = WorkbenchState(
            timeline=(
                *initial_items,
                TimelineItem(
                    key="followed",
                    kind=TimelineKind.ASSISTANT,
                    title="助手",
                    body="followed answer",
                    status="complete",
                ),
            )
        )
        app._render_state()
        await pilot.pause()
        assert app.query_one("#new-content-indicator").display is False

        timeline.scroll_home(animate=False)
        await pilot.pause()
        assert timeline.is_vertical_scroll_end is False

        app.workbench_state = WorkbenchState(
            timeline=(
                *initial_items,
                TimelineItem(
                    key="followed",
                    kind=TimelineKind.ASSISTANT,
                    title="助手",
                    body="followed answer",
                    status="complete",
                ),
                TimelineItem(
                    key="latest",
                    kind=TimelineKind.ASSISTANT,
                    title="助手",
                    body="new answer",
                    status="complete",
                ),
            )
        )
        app._render_state()
        await pilot.pause()

        assert app.query_one("#new-content-indicator").display is True
        await pilot.click("#new-content-indicator")
        await pilot.pause()
        assert timeline.is_vertical_scroll_end is True
        assert app.query_one("#new-content-indicator").display is False


def test_timeline_stops_following_when_user_scrolls_up(tmp_path: Path) -> None:
    asyncio.run(_check_smart_scroll_anchor(tmp_path))


async def _check_stale_mouse_target_is_ignored(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)

    async with app.run_test(size=(90, 24)):
        orphan = Markdown("已经脱离时间线的旧消息", classes="message-markdown")
        assert orphan.is_attached is False

        event = events.MouseDown(
            None,
            x=10,
            y=10,
            delta_x=0,
            delta_y=0,
            button=1,
            shift=False,
            meta=False,
            ctrl=False,
        )
        with patch.object(
            app.screen,
            "get_widget_and_offset_at",
            return_value=(orphan, Offset(0, 0)),
        ):
            await app.on_event(event)

        assert event.is_forwarded is False
        assert app.is_running is True


def test_stale_timeline_mouse_target_does_not_crash_app(tmp_path: Path) -> None:
    asyncio.run(_check_stale_mouse_target_is_ignored(tmp_path))


async def _check_closing_cancels_worker(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    controller = BlockingController()
    app = _app(store, state, [controller])

    async with app.run_test(size=(100, 30)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("long task")
        composer.focus()
        await pilot.press("enter")
        await pilot.pause(0.05)
        app.exit(0)

    assert controller.token is not None and controller.token.cancelled is True


def test_closing_tui_cancels_active_worker(tmp_path: Path) -> None:
    asyncio.run(_check_closing_cancels_worker(tmp_path))
