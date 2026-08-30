from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from textual.widgets import Collapsible, Static, TabbedContent, TextArea

from coding_agent.agent.controller import TaskReport
from coding_agent.agent.termination import TerminationReason
from coding_agent.application.runner import ApplicationRunner
from coding_agent.cancellation import CancellationToken
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    InteractionRequest,
    PermissionMode,
)
from coding_agent.models.streaming import text_delta
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.persistence.store import SessionStore
from coding_agent.session import SessionState
from coding_agent.ui.tui.app import CodingAgentTui
from coding_agent.ui.tui.screens import InteractionScreen, PanelScreen, SessionPickerScreen
from coding_agent.ui.tui.view_model import TimelineItem, TimelineKind, WorkbenchState


class ImmediateController:
    event_sink = None

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.token = token

    def run_task(self, task: str) -> TaskReport:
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
            options=["allow_once", "deny", "cancel"],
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
        return TaskReport(
            stop_reason=TerminationReason.USER_CANCELLED,
            iterations=1,
        )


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
        return TaskReport(
            stop_reason=TerminationReason.USER_CANCELLED,
            iterations=0,
        )


def _store(tmp_path: Path) -> tuple[SessionStore, SessionState]:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    return store, store.create(title="Current").state


def _runner_factory(store: SessionStore, controllers: list[object]):
    def factory(state: SessionState) -> ApplicationRunner:
        broker = InteractionBroker(
            store.journal(state.session_id),
            session_id=state.session_id,
        )
        controller = controllers.pop(0) if controllers else ImmediateController()
        if controller is AskingController:
            controller = AskingController(broker)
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


async def _check_tui_mounts_consistent_workbench_and_hides_sidebar_when_narrow(
    tmp_path: Path,
) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)

    async with app.run_test(size=(100, 30)):
        assert app.query_one("#status-bar", Static)
        assert app.query_one("#timeline")
        assert app.query_one("#sidebar", TabbedContent)
        assert app.query_one("#composer", TextArea)
        assert app.has_class("narrow") is False

        app._update_responsive_class(72)

        assert app.has_class("narrow") is True
        assert app.query_one("#sidebar").display is False


def test_tui_mounts_consistent_workbench_and_hides_sidebar_when_narrow(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_tui_mounts_consistent_workbench_and_hides_sidebar_when_narrow(tmp_path))


def test_narrow_panel_action_builds_project_panel_modal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)
    app.current_session_id = state.session_id
    app._update_responsive_class(72)
    captured: list[PanelScreen] = []

    async def capture(screen: PanelScreen) -> None:
        captured.append(screen)

    monkeypatch.setattr(app, "push_screen", capture)

    asyncio.run(app.action_toggle_sidebar())

    assert len(captured) == 1
    assert captured[0]._session == app._session_text()


async def _check_tui_with_history_requires_explicit_new_or_resume_choice(
    tmp_path: Path,
) -> None:
    store, _ = _store(tmp_path)
    existing = store.create(title="Existing session")
    app = _app(store, None)

    async with app.run_test(size=(100, 30)) as pilot:
        assert isinstance(app.screen, SessionPickerScreen)
        assert existing.state.session_id in app.screen.session_ids
        assert app.current_session_id is None

        await pilot.click("#new-session")
        await pilot.pause()

        assert app.current_session_id is not None
        assert app.current_session_id != existing.state.session_id


def test_tui_with_history_requires_explicit_new_or_resume_choice(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_tui_with_history_requires_explicit_new_or_resume_choice(tmp_path))


async def _check_cancelling_initial_session_picker_closes_without_attaching(
    tmp_path: Path,
) -> None:
    store, _ = _store(tmp_path)
    app = _app(store, None)

    async with app.run_test(size=(100, 30)) as pilot:
        assert isinstance(app.screen, SessionPickerScreen)
        await pilot.press("escape")

    assert app.current_session_id is None
    assert app.return_value == 0


def test_cancelling_initial_session_picker_closes_without_attaching(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_cancelling_initial_session_picker_closes_without_attaching(tmp_path))


async def _check_tui_streams_to_real_timeline_without_duplicate_final_text(
    tmp_path: Path,
) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state, [ImmediateController()])

    async with app.run_test(size=(110, 32)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("inspect")
        composer.focus()
        await pilot.press("ctrl+enter")
        await pilot.pause(0.2)

        assert app.workbench_state.timeline[-1].body == "streamed response"
        assert [item.body for item in app.workbench_state.timeline].count("streamed response") == 1
        assert composer.disabled is False


def test_tui_streams_to_real_timeline_without_duplicate_final_text(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_tui_streams_to_real_timeline_without_duplicate_final_text(tmp_path))


async def _check_timeline_collapses_reasoning_and_tool_details(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)

    async with app.run_test(size=(110, 32)) as pilot:
        app.workbench_state = WorkbenchState(
            timeline=(
                TimelineItem(
                    key="answer",
                    kind=TimelineKind.ASSISTANT,
                    title="Assistant",
                    body="final answer",
                    reasoning="private reasoning",
                    status="completed",
                ),
                TimelineItem(
                    key="call-1",
                    kind=TimelineKind.TOOL,
                    title="Bash",
                    body="python -m pytest focused.py",
                    details="exit_code: 0",
                    status="succeeded",
                ),
            )
        )
        app._render_state()
        await pilot.pause()

        assert app.query_one("#reasoning-answer", Collapsible).collapsed is True
        assert app.query_one("#tool-call-1", Collapsible).collapsed is True


def test_timeline_collapses_reasoning_and_tool_details(tmp_path: Path) -> None:
    asyncio.run(_check_timeline_collapses_reasoning_and_tool_details(tmp_path))


async def _check_permission_modal_defaults_to_cancel_and_records_explicit_deny(
    tmp_path: Path,
) -> None:
    store, state = _store(tmp_path)
    controllers: list[object] = [AskingController]
    app = _app(store, state, controllers)

    async with app.run_test(size=(100, 30)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("ask before running")
        composer.focus()
        await pilot.press("ctrl+enter")
        await pilot.pause(0.15)

        assert isinstance(app.screen, InteractionScreen)
        assert "python -m pytest focused.py" in app.screen.request.body
        await pilot.click("#choice-deny")
        await pilot.pause(0.15)

        assert app.last_interaction_choice == "deny"
        assert composer.disabled is False


def test_permission_modal_defaults_to_cancel_and_records_explicit_deny(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_permission_modal_defaults_to_cancel_and_records_explicit_deny(tmp_path))


async def _check_plan_and_ask_modals_capture_response_and_escape_cancels(
    tmp_path: Path,
) -> None:
    store, state = _store(tmp_path)
    app = _app(store, state)
    decisions: list[InteractionDecision] = []

    async with app.run_test(size=(100, 30)) as pilot:
        plan_request = InteractionRequest.new(
            session_id=state.session_id,
            kind=InteractionKind.PLAN_APPROVAL,
            body="Approve plan version 2?",
            options=["approve", "modify", "cancel"],
        )
        await app.push_screen(InteractionScreen(plan_request), decisions.append)
        response = app.screen.query_one("#interaction-response", TextArea)
        response.load_text("Add a failure-path verification step")
        await pilot.click("#choice-modify")
        await pilot.pause()

        assert decisions[-1].choice == "modify"
        assert decisions[-1].response == "Add a failure-path verification step"

        ask_request = InteractionRequest.new(
            session_id=state.session_id,
            kind=InteractionKind.ASK_USER,
            body="Which file should be changed?",
        )
        await app.push_screen(InteractionScreen(ask_request), decisions.append)
        app.screen.query_one("#interaction-response", TextArea).load_text("src/example.py")
        await pilot.click("#choice-respond")
        await pilot.pause()

        assert decisions[-1].choice == "respond"
        assert decisions[-1].response == "src/example.py"

        permission_request = InteractionRequest.new(
            session_id=state.session_id,
            kind=InteractionKind.PERMISSION,
            body="Run command: rm generated.tmp",
            options=["allow_once", "deny", "cancel"],
        )
        await app.push_screen(InteractionScreen(permission_request), decisions.append)
        await pilot.press("escape")
        await pilot.pause()

        assert decisions[-1].choice == "cancel"


def test_plan_and_ask_modals_capture_response_and_escape_cancels(
    tmp_path: Path,
) -> None:
    asyncio.run(_check_plan_and_ask_modals_capture_response_and_escape_cancels(tmp_path))


async def _check_ctrl_c_cancels_worker_without_exiting_tui(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    controller = BlockingController()
    app = _app(store, state, [controller])

    async with app.run_test(size=(100, 30)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("long task")
        composer.focus()
        await pilot.press("ctrl+enter")
        await pilot.pause(0.05)
        await pilot.press("ctrl+c")
        await pilot.pause(0.15)

        assert controller.token is not None
        assert controller.token.cancelled is True
        assert app.is_running is True
        assert composer.disabled is False


def test_ctrl_c_cancels_worker_without_exiting_tui(tmp_path: Path) -> None:
    asyncio.run(_check_ctrl_c_cancels_worker_without_exiting_tui(tmp_path))


async def _check_closing_tui_cancels_active_worker(tmp_path: Path) -> None:
    store, state = _store(tmp_path)
    controller = BlockingController()
    app = _app(store, state, [controller])

    async with app.run_test(size=(100, 30)) as pilot:
        composer = app.query_one("#composer", TextArea)
        composer.load_text("long task")
        composer.focus()
        await pilot.press("ctrl+enter")
        await pilot.pause(0.05)
        app.exit(0)

    assert controller.token is not None
    assert controller.token.cancelled is True


def test_closing_tui_cancels_active_worker(tmp_path: Path) -> None:
    asyncio.run(_check_closing_tui_cancels_active_worker(tmp_path))
