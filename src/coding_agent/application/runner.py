"""Single-worker application boundary for one persisted Agent session."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Protocol

from coding_agent.agent.controller import TaskReport
from coding_agent.agent.termination import TerminationReason
from coding_agent.cancellation import CancellationToken
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.models.types import AgentPhase, Message, MessageRole, _require_nonempty_string
from coding_agent.observability.live_bus import LiveEventBus
from coding_agent.persistence.journal import PersistenceError, SessionEventKind
from coding_agent.persistence.recorder import JournalSessionRecorder
from coding_agent.persistence.store import SessionStore
from coding_agent.session import SessionState


class RunnerBusyError(RuntimeError):
    """Raised when a session already has an uncollected active task."""


class RunnerClosedError(RuntimeError):
    """Raised when work is submitted after runner shutdown."""


class _Controller(Protocol):
    def bind_cancellation_token(self, token: CancellationToken) -> None: ...

    def run_task(self, task: str) -> TaskReport: ...

    def request_context_compaction(self) -> None: ...

    def compact_context_now(self) -> bool: ...


class ApplicationRunner:
    """Own one session worker, cancellation token, broker, and live event bus."""

    def __init__(
        self,
        *,
        controller: _Controller,
        state: SessionState,
        session_store: SessionStore,
        interaction_broker: InteractionBroker,
        event_bus: LiveEventBus | None = None,
    ) -> None:
        if not callable(getattr(controller, "run_task", None)):
            raise TypeError("controller must provide run_task()")
        if not callable(getattr(controller, "bind_cancellation_token", None)):
            raise TypeError("controller must provide bind_cancellation_token()")
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")
        if not isinstance(session_store, SessionStore):
            raise TypeError("session_store must be SessionStore")
        if not isinstance(interaction_broker, InteractionBroker):
            raise TypeError("interaction_broker must be InteractionBroker")
        if interaction_broker.session_id != state.session_id:
            raise ValueError("interaction broker must belong to runner session")
        if event_bus is not None and not isinstance(event_bus, LiveEventBus):
            raise TypeError("event_bus must be LiveEventBus or None")
        if session_store.workspace_root != Path(state.workspace_root).resolve():
            raise ValueError("session state workspace does not match session store")
        self.controller = controller
        self.state = state
        self.session_store = session_store
        self.interaction_broker = interaction_broker
        self.event_bus = event_bus or LiveEventBus()
        if hasattr(controller, "event_sink"):
            controller.event_sink = self.event_bus
        bind_recorder = getattr(controller, "bind_session_recorder", None)
        if callable(bind_recorder):
            bind_recorder(JournalSessionRecorder(interaction_broker.journal))
        self._condition = threading.Condition()
        self._worker: threading.Thread | None = None
        self._token: CancellationToken | None = None
        self._report: TaskReport | None = None
        self._closed = False

    @property
    def busy(self) -> bool:
        with self._condition:
            return self._worker is not None

    @property
    def closed(self) -> bool:
        with self._condition:
            return self._closed

    @property
    def cancellation_token(self) -> CancellationToken | None:
        with self._condition:
            return self._token

    def start(self, task: str) -> None:
        task = _require_nonempty_string(task, "task")
        with self._condition:
            if self._closed:
                raise RunnerClosedError("application runner is closed")
            if self._worker is not None:
                raise RunnerBusyError("an active task is already running")
            if self.interaction_broker.pending_request is not None:
                try:
                    self.interaction_broker.discard_orphaned_pending()
                except ValueError:
                    pass
            self.session_store.ensure_title(self.state.session_id, task)
            self.session_store.append_event(
                self.state.session_id,
                SessionEventKind.USER_MESSAGE,
                {"message": Message(role=MessageRole.USER, content=task).to_dict()},
            )
            token = CancellationToken()
            self.controller.bind_cancellation_token(token)
            self._token = token
            self._report = None
            self._worker = threading.Thread(
                target=self._run,
                args=(task,),
                name=f"coding-agent-{self.state.session_id}",
                daemon=True,
            )
            self._worker.start()

    def cancel(self) -> bool:
        with self._condition:
            token = self._token
            active = self._worker is not None
        if not active or token is None:
            return False
        token.cancel()
        if self.interaction_broker.pending_request is not None:
            try:
                self.interaction_broker.cancel_pending()
            except ValueError:
                pass
        return True

    def request_context_compaction(self) -> bool:
        with self._condition:
            active = self._worker is not None
        if active:
            request = getattr(self.controller, "request_context_compaction", None)
            if not callable(request):
                return False
            request()
            return True
        compact_now = getattr(self.controller, "compact_context_now", None)
        if callable(compact_now) and compact_now() is True:
            self.session_store.snapshot(
                self.state,
                pending_interaction=self.interaction_broker.pending_request,
            )
            return True
        return self.session_store.compact_completed_context(self.state)

    def abandon_interrupted_task(self) -> None:
        with self._condition:
            if self._worker is not None:
                raise RunnerBusyError("cannot end an interrupted task while work is running")
        if self.state.active_task_start_index is None:
            return
        self.state.active_task_start_index = None
        self.state.active_checkpoint = None
        self.state.current_plan.clear()
        self.state.phase = AgentPhase.INITIALIZING
        self.state.iteration_count = 0
        self.state.consecutive_error_count = 0
        self.session_store.append_event(
            self.state.session_id,
            SessionEventKind.TASK_TERMINATED,
            {"reason": "user_abandoned", "resumable": False},
        )
        self.session_store.snapshot(self.state)

    def wait(self, timeout: float | None = None) -> TaskReport:
        with self._condition:
            worker = self._worker
        if worker is None:
            raise RuntimeError("there is no active task to wait for")
        worker.join(timeout=timeout)
        if worker.is_alive():
            raise TimeoutError("application runner task did not finish in time")
        with self._condition:
            report = self._report
            if report is None:
                raise RuntimeError("application runner finished without a task report")
            self._worker = None
            self._token = None
            self._report = None
            return report

    def close(self, timeout: float | None = None) -> None:
        with self._condition:
            if self._closed:
                return
            self._closed = True
            active = self._worker is not None
        if active:
            self.cancel()
            self.wait(timeout=timeout)

    def _run(self, task: str) -> None:
        try:
            report = self.controller.run_task(task)
            if not isinstance(report, TaskReport):
                raise TypeError("controller returned an invalid task report")
        except Exception:
            report = TaskReport(
                stop_reason=TerminationReason.INTERNAL_ERROR,
                iterations=self.state.iteration_count,
                error="agent failed unexpectedly",
            )
        try:
            self.session_store.append_event(
                self.state.session_id,
                SessionEventKind.TASK_TERMINATED,
                {
                    "reason": report.stop_reason.value,
                    "resumable": self.state.active_task_start_index is not None,
                },
            )
            self.session_store.snapshot(
                self.state,
                pending_interaction=self.interaction_broker.pending_request,
            )
        except (PersistenceError, TypeError, ValueError):
            report = TaskReport(
                stop_reason=TerminationReason.INTERNAL_ERROR,
                iterations=self.state.iteration_count,
                error="session state could not be saved",
            )
        with self._condition:
            self._report = report
            self._condition.notify_all()
