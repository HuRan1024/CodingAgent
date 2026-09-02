from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from coding_agent.agent.controller import TaskReport
from coding_agent.agent.termination import TerminationReason
from coding_agent.application.runner import (
    ApplicationRunner,
    RunnerBusyError,
    RunnerClosedError,
)
from coding_agent.cancellation import CancellationToken
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import InteractionKind, InteractionRequest
from coding_agent.models.streaming import text_delta
from coding_agent.models.types import Message, MessageRole
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.persistence.journal import SessionEventKind
from coding_agent.persistence.store import SessionRecoveryStatus, SessionStore
from coding_agent.session import TaskSummary


class BlockingController:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.tokens: list[CancellationToken] = []
        self.tasks: list[str] = []

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.tokens.append(token)

    def run_task(self, task: str) -> TaskReport:
        self.tasks.append(task)
        self.started.set()
        token = self.tokens[-1]
        while not token.cancelled:
            time.sleep(0.005)
        return TaskReport(
            stop_reason=TerminationReason.USER_CANCELLED,
            iterations=0,
        )


class ImmediateController:
    def __init__(self, *, failure: BaseException | None = None) -> None:
        self.failure = failure
        self.tokens: list[CancellationToken] = []

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.tokens.append(token)

    def run_task(self, task: str) -> TaskReport:
        if self.failure is not None:
            raise self.failure
        return TaskReport(
            stop_reason=TerminationReason.ASSISTANT_RESPONSE,
            iterations=1,
            final_text=f"response: {task}",
        )


class CompactingController(ImmediateController):
    def __init__(self) -> None:
        super().__init__()
        self.immediate_compactions = 0

    def compact_context_now(self) -> bool:
        self.immediate_compactions += 1
        return True


class EventController(ImmediateController):
    event_sink = None

    def run_task(self, task: str) -> TaskReport:
        assert self.event_sink is not None
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.MODEL_STREAM_EVENT,
                session_id=None,
                data=text_delta("incremental").to_dict(),
            )
        )
        return super().run_task(task)


def _runner(
    tmp_path: Path,
    controller: BlockingController | ImmediateController,
) -> tuple[ApplicationRunner, SessionStore]:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    recovery = store.create()
    broker = InteractionBroker(
        store.journal(recovery.state.session_id),
        session_id=recovery.state.session_id,
    )
    return (
        ApplicationRunner(
            controller=controller,
            state=recovery.state,
            session_store=store,
            interaction_broker=broker,
        ),
        store,
    )


def test_runner_allows_one_active_task_and_reuses_after_wait(tmp_path: Path) -> None:
    controller = BlockingController()
    runner, _ = _runner(tmp_path, controller)

    runner.start("first")
    assert controller.started.wait(timeout=1.0)
    with pytest.raises(RunnerBusyError, match="active"):
        runner.start("second")

    assert runner.cancel() is True
    report = runner.wait(timeout=1.0)
    assert report.stop_reason is TerminationReason.USER_CANCELLED

    controller.started.clear()
    runner.start("second")
    assert controller.started.wait(timeout=1.0)
    runner.cancel()
    runner.wait(timeout=1.0)
    assert controller.tasks == ["first", "second"]
    assert len(controller.tokens) == 2
    assert controller.tokens[0] is not controller.tokens[1]


def test_runner_persists_task_boundary_and_sanitizes_worker_exception(
    tmp_path: Path,
) -> None:
    controller = ImmediateController(failure=RuntimeError("secret provider payload"))
    runner, store = _runner(tmp_path, controller)

    runner.start("inspect")
    report = runner.wait(timeout=1.0)

    assert report.stop_reason is TerminationReason.INTERNAL_ERROR
    assert report.error == "agent failed unexpectedly"
    assert "secret" not in (report.error or "")
    events = store.journal(runner.state.session_id).read_valid()
    assert [event.kind for event in events] == [
        SessionEventKind.USER_MESSAGE,
        SessionEventKind.TASK_TERMINATED,
    ]
    recovered = store.resume(runner.state.session_id)
    assert recovered.status is SessionRecoveryStatus.READY


def test_runner_discards_orphaned_recovered_interaction_before_new_task(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    recovery = store.create()
    request = InteractionRequest.new(
        session_id=recovery.state.session_id,
        kind=InteractionKind.PLAN_APPROVAL,
        body="Approve the interrupted plan?",
        options=["approve", "modify", "cancel"],
    )
    broker = InteractionBroker(
        store.journal(recovery.state.session_id),
        session_id=recovery.state.session_id,
        pending_request=request,
    )
    runner = ApplicationRunner(
        controller=ImmediateController(),
        state=recovery.state,
        session_store=store,
        interaction_broker=broker,
    )

    runner.start("continue safely")
    runner.wait(timeout=1.0)

    assert broker.pending_request is None
    events = store.journal(recovery.state.session_id).read_valid()
    assert events[0].kind is SessionEventKind.INTERACTION_DECISION
    assert events[0].data["decision"]["choice"] == "cancel"


def test_runner_compacts_interrupted_context_while_idle(tmp_path: Path) -> None:
    controller = CompactingController()
    runner, _ = _runner(tmp_path, controller)
    runner.state.active_task_start_index = 0

    compacted = runner.request_context_compaction()

    assert compacted is True
    assert controller.immediate_compactions == 1
    assert runner.busy is False


def test_runner_compacts_completed_context_while_idle_and_keeps_summaries(
    tmp_path: Path,
) -> None:
    runner, store = _runner(tmp_path, ImmediateController())
    runner.state.messages.extend(
        [
            Message(role=MessageRole.USER, content="完成第一个任务"),
            Message(role=MessageRole.ASSISTANT, content="已经完成"),
        ]
    )
    runner.state.task_summaries.append(
        TaskSummary(user_request="完成第一个任务", result="已经完成")
    )

    compacted = runner.request_context_compaction()

    assert compacted is True
    assert runner.state.messages == []
    assert len(runner.state.task_summaries) == 1
    recovered = store.resume(runner.state.session_id).state
    assert recovered.messages == []
    assert recovered.task_summaries == runner.state.task_summaries


def test_close_cancels_active_task_and_waits_for_worker(tmp_path: Path) -> None:
    controller = BlockingController()
    runner, _ = _runner(tmp_path, controller)
    runner.start("wait")
    assert controller.started.wait(timeout=1.0)

    runner.close(timeout=1.0)

    assert runner.closed is True
    assert runner.busy is False
    assert controller.tokens[-1].cancelled is True
    with pytest.raises(RunnerClosedError, match="closed"):
        runner.start("again")


def test_runner_publishes_controller_events_without_affecting_report(tmp_path: Path) -> None:
    controller = EventController()
    runner, _ = _runner(tmp_path, controller)
    received: list[AgentEvent] = []
    runner.event_bus.subscribe(received.append)

    runner.start("stream")
    report = runner.wait(timeout=1.0)

    assert report.final_text == "response: stream"
    assert received[0].data["kind"] == "text_delta"
    assert received[0].data["delta"] == "incremental"
