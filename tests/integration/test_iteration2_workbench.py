from __future__ import annotations

import json
import shutil
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from coding_agent.agent.controller import AgentController, TaskReport
from coding_agent.agent.termination import TerminationReason
from coding_agent.application.runner import ApplicationRunner
from coding_agent.cancellation import CancellationToken
from coding_agent.cli import InteractiveSession
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    PermissionDecision,
    PermissionMode,
)
from coding_agent.models.base import ModelProviderError
from coding_agent.models.fake import FakeModelProvider
from coding_agent.models.streaming import (
    ModelStreamEvent,
    finish_event,
    reasoning_delta,
    text_delta,
    tool_delta,
    tool_start,
    usage_event,
)
from coding_agent.models.types import (
    Message,
    MessageRole,
    ModelResponse,
    PlanItem,
    PlanStatus,
    ToolCall,
    UsageInfo,
)
from coding_agent.observability.events import AgentEvent
from coding_agent.observability.live_bus import LiveEventBus
from coding_agent.permissions.gate import PermissionAction, PermissionGate
from coding_agent.persistence.journal import (
    PersistenceError,
    SessionEvent,
    SessionEventKind,
)
from coding_agent.persistence.store import SessionRecoveryStatus, SessionStore
from coding_agent.persistence.types import SessionProjectMismatch
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolContext
from coding_agent.tools.registry import create_default_runtime
from coding_agent.ui.tui.view_model import (
    TimelineKind,
    WorkbenchState,
    append_user_message,
    reduce_event,
)


def _tool_response(call_id: str, name: str, arguments: dict) -> ModelResponse:
    return ModelResponse(
        message=Message(
            role=MessageRole.ASSISTANT,
            content=None,
            tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)],
        ),
        finish_reason="tool_calls",
        usage=UsageInfo(prompt_tokens=8, completion_tokens=3, total_tokens=11),
    )


def _streamed_plan(arguments: dict) -> tuple[ModelStreamEvent, ...]:
    encoded = json.dumps(arguments, ensure_ascii=False, separators=(",", ":"))
    midpoint = len(encoded) // 2
    return (
        reasoning_delta("Inspect the request, then propose one verifiable step."),
        tool_start(index=0, call_id="plan-1", name="update_plan"),
        tool_delta(index=0, arguments_delta=encoded[:midpoint]),
        tool_delta(index=0, arguments_delta=encoded[midpoint:]),
        finish_event("tool_calls"),
        usage_event(UsageInfo(prompt_tokens=12, completion_tokens=7, total_tokens=19)),
    )


def _plan(status: str) -> dict:
    return {
        "items": [
            {
                "id": "repair",
                "description": "Create and repair the requested artifact",
                "status": status,
                "verification": "grep confirms the final content",
            }
        ]
    }


def _runner_stack(
    workspace: Path,
    store: SessionStore,
    state: SessionState,
    provider: object,
) -> tuple[ApplicationRunner, InteractionBroker, PermissionGate, list[AgentEvent]]:
    broker = InteractionBroker(store.journal(state.session_id), session_id=state.session_id)
    gate = PermissionGate(PermissionMode.PLAN, broker=broker)
    bus = LiveEventBus()
    events: list[AgentEvent] = []
    bus.subscribe(events.append)
    controller = AgentController(
        provider=provider,  # type: ignore[arg-type]
        runtime=create_default_runtime(workspace, permission_gate=gate),
        state=state,
        permission_gate=gate,
        event_sink=bus,
    )
    runner = ApplicationRunner(
        controller=controller,
        state=state,
        session_store=store,
        interaction_broker=broker,
        event_bus=bus,
    )
    return runner, broker, gate, events


def _respond_in_order(
    broker: InteractionBroker,
    decisions: list[tuple[InteractionKind, str]],
) -> tuple[threading.Thread, list[BaseException]]:
    errors: list[BaseException] = []

    def respond() -> None:
        previous_request_id: str | None = None
        try:
            for expected_kind, choice in decisions:
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    request = broker.pending_request
                    if request is not None and request.request_id != previous_request_id:
                        assert request.kind is expected_kind
                        broker.respond(
                            InteractionDecision(
                                request_id=request.request_id,
                                choice=choice,
                            )
                        )
                        previous_request_id = request.request_id
                        break
                    time.sleep(0.005)
                else:
                    raise AssertionError("expected interaction request was not published")
        except BaseException as exc:  # pragma: no cover - asserted in the parent thread
            errors.append(exc)

    worker = threading.Thread(target=respond, daemon=True)
    worker.start()
    return worker, errors


def test_iteration2_workbench_completes_and_restores_the_approved_repair(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create(title="Repair artifact")
    command = "grep -q '^fixed$' artifact.txt"
    provider = FakeModelProvider(
        [
            _streamed_plan(_plan("pending")),
            _tool_response("submit-1", "submit_plan", {}),
            _tool_response("plan-2", "update_plan", _plan("in_progress")),
            _tool_response(
                "write-1",
                "write_file",
                {"path": "artifact.txt", "content": "broken\n"},
            ),
            _tool_response("verify-1", "run_command", {"command": command}),
            _tool_response(
                "repair-1",
                "replace_text",
                {
                    "path": "artifact.txt",
                    "old_text": "broken",
                    "new_text": "fixed",
                    "expected_replacements": 1,
                },
            ),
            _tool_response("verify-2", "run_command", {"command": command}),
            _tool_response("plan-3", "update_plan", _plan("completed")),
            _tool_response(
                "finish-1",
                "finish_task",
                {
                    "summary": "Repaired artifact.txt.",
                    "verification": "grep confirmed the exact final content.",
                    "limitations": "No integration suite was run in this scenario.",
                },
            ),
        ]
    )
    runner, broker, gate, events = _runner_stack(
        workspace,
        store,
        created.state,
        provider,
    )
    responder, responder_errors = _respond_in_order(
        broker,
        [
            (InteractionKind.PLAN_APPROVAL, "approve"),
            (InteractionKind.PERMISSION, PermissionDecision.ALLOW_ONCE.value),
            (InteractionKind.PERMISSION, PermissionDecision.ALLOW_FOR_RUN.value),
            (InteractionKind.PERMISSION, PermissionDecision.ALLOW_ONCE.value),
        ],
    )

    runner.start("Repair the artifact and verify the result")
    report = runner.wait(timeout=10.0)
    responder.join(timeout=1.0)

    assert responder_errors == []
    assert report.stop_reason is TerminationReason.SUCCESS
    assert report.summary == "Repaired artifact.txt."
    assert (workspace / "artifact.txt").read_text(encoding="utf-8") == "fixed\n"
    assert created.state.current_plan[0].status is PlanStatus.COMPLETED
    assert gate.effective_mode is PermissionMode.PLAN

    journal_events = store.journal(created.state.session_id).read_valid()
    assert [event.sequence for event in journal_events] == list(range(1, len(journal_events) + 1))
    assert journal_events[0].kind is SessionEventKind.USER_MESSAGE
    assert journal_events[-1].kind is SessionEventKind.TASK_TERMINATED
    assert sum(event.kind is SessionEventKind.ASSISTANT_MESSAGE for event in journal_events) == 9
    assert sum(event.kind is SessionEventKind.PLAN_UPDATED for event in journal_events) == 3
    assert sum(event.kind is SessionEventKind.TOOL_CALL_INTENT for event in journal_events) == 4
    assert sum(event.kind is SessionEventKind.TOOL_RESULT for event in journal_events) == 9

    restored = store.resume(created.state.session_id)
    assert restored.status is SessionRecoveryStatus.READY
    assert restored.state.to_dict() == created.state.to_dict()

    view = append_user_message(WorkbenchState(), "Repair the artifact and verify the result")
    for event in events:
        view = reduce_event(view, event)
    assert view.task_status == TerminationReason.SUCCESS.value
    assert view.plan[0].status == PlanStatus.COMPLETED.value
    assert view.context["estimated_chars"] > 0
    assert view.context["api_usage"] == {
        "prompt_tokens": 8,
        "completion_tokens": 3,
        "total_tokens": 11,
    }
    assert any(item.kind is TimelineKind.ASSISTANT and item.reasoning for item in view.timeline)
    assert any(
        item.kind is TimelineKind.TOOL and item.key == "verify-1" and item.status == "failed"
        for item in view.timeline
    )
    assert any(
        item.kind is TimelineKind.TOOL and item.key == "verify-2" and item.status == "succeeded"
        for item in view.timeline
    )


class _InterruptedStreamProvider:
    def stream(
        self,
        messages,
        tools,
        cancellation_token: CancellationToken,
    ) -> Iterator[ModelStreamEvent]:
        yield text_delta("draft that must not be durable")
        raise ModelProviderError("connection_error", retryable=True)


def test_stream_interruption_restores_only_durable_user_input_as_interrupted(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create()
    task = "Inspect the interrupted stream"
    store.append_event(
        created.state.session_id,
        SessionEventKind.USER_MESSAGE,
        {"message": Message(role=MessageRole.USER, content=task).to_dict()},
    )
    controller = AgentController(
        provider=_InterruptedStreamProvider(),
        runtime=create_default_runtime(workspace),
        state=created.state,
    )

    report = controller.run_task(task)
    restored = store.resume(created.state.session_id)

    assert report.stop_reason is TerminationReason.MODEL_FAILURE
    assert restored.status is SessionRecoveryStatus.INTERRUPTED
    assert [message.content for message in restored.state.messages] == [task]
    assert all(
        "draft that must not be durable" not in (message.content or "")
        for message in restored.state.messages
    )


def test_persistence_ambiguity_stops_without_retrying_the_completed_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create()
    provider = FakeModelProvider(
        [
            _streamed_plan(_plan("pending")),
            _tool_response("submit-1", "submit_plan", {}),
            _tool_response(
                "write-1",
                "write_file",
                {"path": "ambiguous.txt", "content": "written once\n"},
            ),
            _tool_response("must-not-run", "read_file", {"path": "ambiguous.txt"}),
        ]
    )
    runner, broker, _, _ = _runner_stack(workspace, store, created.state, provider)
    journal = broker.journal
    original_append = journal.append
    failed = False

    def fail_first_tool_result(event: SessionEvent) -> SessionEvent:
        nonlocal failed
        result = event.data.get("result") if event.kind is SessionEventKind.TOOL_RESULT else None
        if isinstance(result, dict) and result.get("call_id") == "write-1" and not failed:
            failed = True
            raise PersistenceError("injected tool result failure")
        return original_append(event)

    monkeypatch.setattr(journal, "append", fail_first_tool_result)
    responder, responder_errors = _respond_in_order(
        broker,
        [
            (InteractionKind.PLAN_APPROVAL, "approve"),
            (InteractionKind.PERMISSION, PermissionDecision.ALLOW_ONCE.value),
        ],
    )

    runner.start("Write one file and stop if persistence is ambiguous")
    report = runner.wait(timeout=5.0)
    responder.join(timeout=1.0)

    assert responder_errors == []
    assert report.stop_reason is TerminationReason.PERSISTENCE_AMBIGUOUS
    assert report.succeeded is False
    assert report.error == (
        "The tool finished and may have changed the workspace, but its result could not "
        "be saved. It will not be retried automatically."
    )
    assert provider.remaining_responses == 1
    assert (workspace / "ambiguous.txt").read_text(encoding="utf-8") == "written once\n"
    assert [event.kind for event in store.journal(created.state.session_id).read_valid()].count(
        SessionEventKind.TOOL_CALL_INTENT
    ) == 1
    assert all(
        event.kind is not SessionEventKind.TOOL_RESULT
        or event.data["result"]["call_id"] != "write-1"
        for event in store.journal(created.state.session_id).read_valid()
    )
    restored = store.resume(created.state.session_id)
    assert restored.status is SessionRecoveryStatus.READY
    assert (workspace / "ambiguous.txt").read_text(encoding="utf-8") == "written once\n"


def test_same_project_sessions_isolate_state_journals_and_temporary_permissions(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    other_workspace = tmp_path / "other-project"
    workspace.mkdir()
    other_workspace.mkdir()
    state_root = tmp_path / "state"
    store = SessionStore(workspace, state_root=state_root)
    first = store.create(title="First")
    second = store.create(title="Second")
    first.state.messages.append(Message(role=MessageRole.USER, content="first only"))
    first.state.current_plan = [
        PlanItem(
            id="first",
            description="First plan",
            status=PlanStatus.PENDING,
            verification="Inspect first session",
        )
    ]
    second.state.messages.append(Message(role=MessageRole.USER, content="second only"))
    second.state.current_plan = [
        PlanItem(
            id="second",
            description="Second plan",
            status=PlanStatus.PENDING,
            verification="Inspect second session",
        )
    ]
    store.snapshot(first.state)
    store.snapshot(second.state)

    first_broker = InteractionBroker(
        store.journal(first.state.session_id),
        session_id=first.state.session_id,
    )
    second_broker = InteractionBroker(
        store.journal(second.state.session_id),
        session_id=second.state.session_id,
    )
    first_gate = PermissionGate(PermissionMode.ASK, broker=first_broker)
    second_gate = PermissionGate(PermissionMode.ASK, broker=second_broker)
    call = ToolCall(
        id="write",
        name="write_file",
        arguments={"path": "shared.txt", "content": "value"},
    )
    context = ToolContext.new(workspace)
    evaluation = first_gate.evaluate(call, context)
    assert evaluation.action is PermissionAction.ASK
    first_gate.remember_for_run(call, context, evaluation)

    assert first_gate.evaluate(call, context).action is PermissionAction.ALLOW
    assert second_gate.evaluate(call, context).action is PermissionAction.ASK
    assert first.metadata.project_id == second.metadata.project_id
    assert first.metadata.workspace == second.metadata.workspace
    assert first.state.session_id != second.state.session_id
    assert store.journal(first.state.session_id).path != store.journal(second.state.session_id).path
    assert store.resume(first.state.session_id).state.messages[0].content == "first only"
    assert store.resume(second.state.session_id).state.messages[0].content == "second only"
    assert store.resume(first.state.session_id).state.current_plan[0].id == "first"
    assert store.resume(second.state.session_id).state.current_plan[0].id == "second"

    other_store = SessionStore(other_workspace, state_root=state_root)
    shutil.copytree(
        store.session_directory(first.state.session_id),
        other_store.session_directory(first.state.session_id),
    )
    with pytest.raises(SessionProjectMismatch):
        other_store.resume(first.state.session_id)


class _StateBoundController:
    def run_task(self, task: str) -> TaskReport:
        return TaskReport(
            stop_reason=TerminationReason.ASSISTANT_RESPONSE,
            iterations=0,
            final_text=task,
        )


def test_plain_status_commands_present_plan_and_context_without_internal_noise(
    tmp_path: Path,
) -> None:
    state = SessionState.new(tmp_path)
    state.current_plan = [
        PlanItem(
            id="repair",
            description="Repair the parser",
            status=PlanStatus.IN_PROGRESS,
            verification="Run parser tests",
        )
    ]
    state.context_statistics = {
        "estimated_chars": 420,
        "budget_chars": 60000,
        "omitted_messages": 2,
        "truncated_tool_messages": 1,
        "exhausted": False,
        "api_usage": {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "total_tokens": 150,
        },
    }
    output: list[str] = []
    session = InteractiveSession(
        controller=_StateBoundController(),  # type: ignore[arg-type]
        state=state,
        output_fn=output.append,
    )

    assert session.handle_command("/plan") is True
    assert session.handle_command("/context") is True

    rendered = "\n".join(output)
    assert "[in_progress] Repair the parser" in rendered
    assert "Verify: Run parser tests" in rendered
    assert "Estimated context: 420 / 60000 chars" in rendered
    assert "Last API usage: 120 prompt + 30 completion = 150 tokens" in rendered
    assert "omitted 2 messages; truncated 1 tool messages" in rendered
    assert "{" not in rendered
