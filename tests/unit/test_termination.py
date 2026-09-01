import threading
import time
from pathlib import Path

import pytest

from coding_agent.agent.termination import TerminationPolicy, TerminationReason
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import InteractionDecision
from coding_agent.models.types import PlanItem, PlanStatus, ToolCall
from coding_agent.persistence.journal import SessionJournal
from coding_agent.planning.manager import PlanManager
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolContext, ToolError, ToolResult
from coding_agent.tools.control import (
    AskUserTool,
    FinishRequest,
    FinishTaskTool,
    SubmitPlanTool,
    UpdatePlanTool,
)
from coding_agent.tools.registry import ToolRegistry, ToolRuntime


def _runtime(tmp_path, tool) -> ToolRuntime:
    registry = ToolRegistry()
    registry.register(tool)
    return ToolRuntime(registry, ToolContext.new(tmp_path))


def _plan_arguments(status: str) -> dict[str, object]:
    return {
        "items": [
            {
                "id": "implement",
                "description": "Implement the behavior",
                "status": status,
                "verification": "Run the focused test",
            }
        ]
    }


def _finish_request() -> FinishRequest:
    return FinishRequest(
        summary="Implemented the fix",
        verification="Targeted tests passed",
        limitations="Full suite not run",
    )


def _state_with_plan(tmp_path, status: PlanStatus) -> SessionState:
    state = SessionState.new(tmp_path)
    state.current_plan = [
        PlanItem(
            id="implement",
            description="Implement the behavior",
            status=status,
            verification="Run the focused test",
        )
    ]
    return state


def _broker(tmp_path: Path, session_id: str) -> InteractionBroker:
    return InteractionBroker(
        SessionJournal.create(tmp_path / "events.jsonl"),
        session_id=session_id,
    )


def _respond_next(
    broker: InteractionBroker,
    *,
    choice: str,
    response: str | None = None,
) -> threading.Thread:
    def respond() -> None:
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            request = broker.pending_request
            if request is not None:
                broker.respond(
                    InteractionDecision(
                        request_id=request.request_id,
                        choice=choice,
                        response=response,
                    )
                )
                return
            time.sleep(0.005)
        raise AssertionError("interaction request was not published")

    worker = threading.Thread(target=respond, daemon=True)
    worker.start()
    return worker


def _successful_result(
    call_id: str,
    tool_name: str,
    *,
    data=None,
    metadata=None,
) -> ToolResult:
    return ToolResult(
        call_id=call_id,
        tool_name=tool_name,
        success=True,
        data=data,
        metadata=metadata or {},
    )


def _failed_result(call_id: str, tool_name: str) -> ToolResult:
    return ToolResult(
        call_id=call_id,
        tool_name=tool_name,
        success=False,
        error=ToolError(type="test_failure", message="test failure"),
    )


def test_update_plan_tool_updates_session_plan_through_runtime(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    runtime = _runtime(tmp_path, UpdatePlanTool(manager))

    result = runtime.execute(
        ToolCall(
            id="plan-1",
            name="update_plan",
            arguments=_plan_arguments("in_progress"),
        )
    )

    assert result.success is True
    assert result.data == _plan_arguments("in_progress")
    assert [item.to_dict() for item in state.current_plan] == _plan_arguments("in_progress")[
        "items"
    ]


def test_update_plan_schema_explains_status_transitions_to_the_model() -> None:
    schema = UpdatePlanTool.spec.to_api_schema()
    description = schema["function"]["description"]
    status_description = schema["function"]["parameters"]["properties"]["items"]["items"][
        "properties"
    ]["status"]["description"]

    assert "pending -> in_progress -> completed" in description
    assert "at most one in_progress" in description
    assert "Do not add a meta item" in description
    assert "New items cannot start as completed" in status_description
    assert (
        "blocked item must return to pending or in_progress before completed" in description.lower()
    )
    assert "completed item may stay completed or reopen as in_progress" in description.lower()
    assert "New items may start as pending, in_progress, or blocked" in status_description
    assert "copy every id, description, and verification exactly" in description
    verification_description = schema["function"]["parameters"]["properties"]["items"]["items"][
        "properties"
    ]["verification"]["description"]
    assert "Do not replace it with observed results" in verification_description


def test_update_plan_tool_returns_structured_error_for_invalid_transition(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update(
        [
            PlanItem(
                id="implement",
                description="Implement the behavior",
                status=PlanStatus.PENDING,
                verification="Run the focused test",
            )
        ]
    )
    runtime = _runtime(tmp_path, UpdatePlanTool(manager))

    result = runtime.execute(
        ToolCall(
            id="plan-2",
            name="update_plan",
            arguments=_plan_arguments("completed"),
        )
    )

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "invalid_plan"
    assert state.current_plan[0].status is PlanStatus.PENDING


def test_finish_tool_only_returns_a_completion_request(tmp_path):
    arguments = {
        "summary": "Implemented the fix",
        "verification": "Targeted tests passed",
        "limitations": "Full suite not run",
    }

    result = _runtime(tmp_path, FinishTaskTool()).execute(
        ToolCall(
            id="finish-1",
            name="finish_task",
            arguments=arguments,
        )
    )

    assert result.success is True
    assert result.data == arguments


def test_finish_tool_accepts_explicit_empty_limitations(tmp_path):
    result = _runtime(tmp_path, FinishTaskTool()).execute(
        ToolCall(
            id="finish-1",
            name="finish_task",
            arguments={
                "summary": "Implemented the fix",
                "verification": "Targeted tests passed",
                "limitations": "",
            },
        )
    )

    assert result.success is True
    assert result.data["limitations"] == ""


def test_submit_plan_rejects_missing_valid_plan_without_requesting_user(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    broker = _broker(tmp_path, state.session_id)
    runtime = _runtime(tmp_path, SubmitPlanTool(manager, broker, state.session_id))

    result = runtime.execute(ToolCall(id="submit-1", name="submit_plan", arguments={}))

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "invalid_plan"
    assert broker.pending_request is None


def test_submit_plan_approves_only_the_current_structure_version(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update([_state_with_plan(tmp_path, PlanStatus.PENDING).current_plan[0]])
    broker = _broker(tmp_path, state.session_id)
    responder = _respond_next(broker, choice="approve")
    runtime = _runtime(tmp_path, SubmitPlanTool(manager, broker, state.session_id))

    result = runtime.execute(ToolCall(id="submit-1", name="submit_plan", arguments={}))
    responder.join(timeout=1.0)

    assert result.success is True
    assert result.data == {"approved": True, "version": 1, "feedback": None}
    assert manager.approved_version == 1
    request_event = broker.journal.read_valid()[0]
    assert request_event.data["request"]["body"].startswith("计划版本：1\n")


def test_submit_plan_returns_modification_feedback_without_approval(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update([_state_with_plan(tmp_path, PlanStatus.PENDING).current_plan[0]])
    broker = _broker(tmp_path, state.session_id)
    responder = _respond_next(
        broker,
        choice="modify",
        response="Split the implementation step",
    )
    runtime = _runtime(tmp_path, SubmitPlanTool(manager, broker, state.session_id))

    result = runtime.execute(ToolCall(id="submit-1", name="submit_plan", arguments={}))
    responder.join(timeout=1.0)

    assert result.success is True
    assert result.data == {
        "approved": False,
        "version": 1,
        "feedback": "Split the implementation step",
    }
    assert manager.is_approved is False


def test_ask_user_returns_structured_answer_from_broker(tmp_path):
    state = SessionState.new(tmp_path)
    broker = _broker(tmp_path, state.session_id)
    responder = _respond_next(
        broker,
        choice="tests/unit",
        response="Focus on unit tests",
    )
    runtime = _runtime(tmp_path, AskUserTool(broker, state.session_id))

    result = runtime.execute(
        ToolCall(
            id="ask-1",
            name="ask_user",
            arguments={
                "question": "Which scope?",
                "options": ["tests/unit", "tests/integration"],
            },
        )
    )
    responder.join(timeout=1.0)

    assert result.success is True
    assert result.data["choice"] == "tests/unit"
    assert result.data["response"] == "Focus on unit tests"
    assert isinstance(result.data["request_id"], str)


def test_ask_user_cancel_returns_explicit_cancelled_error(tmp_path):
    state = SessionState.new(tmp_path)
    broker = _broker(tmp_path, state.session_id)
    responder = _respond_next(broker, choice="cancel")
    runtime = _runtime(tmp_path, AskUserTool(broker, state.session_id))

    result = runtime.execute(
        ToolCall(
            id="ask-1",
            name="ask_user",
            arguments={"question": "Continue?", "options": []},
        )
    )
    responder.join(timeout=1.0)

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "interaction_cancelled"


def test_finish_policy_rejects_empty_plan_even_with_observed_evidence(tmp_path):
    state = SessionState.new(tmp_path)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()
    call = ToolCall(id="check-1", name="read_file", arguments={"path": "a.py"})
    policy.observe_tool_result(
        state,
        call,
        _successful_result("check-1", "read_file", data={"content": "ok"}),
    )

    decision = policy.evaluate_finish(state, _finish_request())

    assert decision.should_stop is False
    assert decision.error_type == "completion_requirements_not_met"


def test_finish_policy_rejects_noncompleted_plan_with_observed_evidence(tmp_path):
    state = _state_with_plan(tmp_path, PlanStatus.IN_PROGRESS)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()
    call = ToolCall(id="check-1", name="read_file", arguments={"path": "a.py"})
    policy.observe_tool_result(
        state,
        call,
        _successful_result("check-1", "read_file", data={"content": "ok"}),
    )

    decision = policy.evaluate_finish(state, _finish_request())

    assert decision.should_stop is False
    assert decision.error_type == "completion_requirements_not_met"


def test_finish_policy_rejects_completed_plan_without_observed_evidence(tmp_path):
    state = _state_with_plan(tmp_path, PlanStatus.COMPLETED)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()

    decision = policy.evaluate_finish(state, _finish_request())

    assert decision.should_stop is False
    assert decision.error_type == "completion_requirements_not_met"


def test_finish_succeeds_only_with_completed_plan_and_observed_evidence(tmp_path):
    state = _state_with_plan(tmp_path, PlanStatus.COMPLETED)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()
    call = ToolCall(
        id="check-1",
        name="run_command",
        arguments={"command": "pytest -q"},
    )
    result = _successful_result(
        "check-1",
        "run_command",
        data={"exit_code": 0, "stdout": "1 passed", "stderr": ""},
        metadata={"timed_out": False},
    )
    policy.observe_tool_result(state, call, result)

    decision = policy.evaluate_finish(state, _finish_request())

    assert decision.should_stop is True
    assert decision.reason is TerminationReason.SUCCESS
    assert decision.succeeded is True


@pytest.mark.parametrize("tool_name", ["list_directory", "read_file", "search_text"])
def test_successful_read_only_tools_count_as_verification(tmp_path, tool_name):
    state = _state_with_plan(tmp_path, PlanStatus.COMPLETED)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()
    call = ToolCall(id="check-1", name=tool_name, arguments={"path": "."})
    policy.observe_tool_result(
        state,
        call,
        _successful_result("check-1", tool_name, data={"observed": True}),
    )

    assert policy.evaluate_finish(state, _finish_request()).succeeded is True


@pytest.mark.parametrize(
    ("call", "result"),
    [
        (
            ToolCall(
                id="write-1",
                name="write_file",
                arguments={"path": "a.py", "content": "x"},
            ),
            _successful_result("write-1", "write_file", data={"path": "a.py"}),
        ),
        (
            ToolCall(
                id="command-1",
                name="run_command",
                arguments={"command": "pytest -q"},
            ),
            _successful_result(
                "command-1",
                "run_command",
                data={"exit_code": 1, "stdout": "", "stderr": "failed"},
                metadata={"timed_out": False},
            ),
        ),
        (
            ToolCall(
                id="command-2",
                name="run_command",
                arguments={"command": "pytest -q"},
            ),
            _successful_result(
                "command-2",
                "run_command",
                data={"exit_code": -15, "stdout": "", "stderr": ""},
                metadata={"timed_out": True},
            ),
        ),
        (
            ToolCall(id="read-1", name="read_file", arguments={"path": "a.py"}),
            _failed_result("read-1", "read_file"),
        ),
    ],
)
def test_nonqualifying_tool_results_do_not_count_as_verification(tmp_path, call, result):
    state = _state_with_plan(tmp_path, PlanStatus.COMPLETED)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()
    policy.observe_tool_result(state, call, result)

    decision = policy.evaluate_finish(state, _finish_request())

    assert decision.should_stop is False
    assert decision.error_type == "completion_requirements_not_met"


def test_successful_mutation_invalidates_earlier_verification(tmp_path):
    state = _state_with_plan(tmp_path, PlanStatus.COMPLETED)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()
    read_call = ToolCall(id="read-1", name="read_file", arguments={"path": "a.py"})
    policy.observe_tool_result(
        state,
        read_call,
        _successful_result("read-1", "read_file", data={"content": "old"}),
    )
    write_call = ToolCall(
        id="write-1",
        name="write_file",
        arguments={"path": "a.py", "content": "new"},
    )
    policy.observe_tool_result(
        state,
        write_call,
        _successful_result("write-1", "write_file", data={"path": "a.py"}),
    )

    decision = policy.evaluate_finish(state, _finish_request())

    assert decision.should_stop is False
    assert decision.error_type == "completion_requirements_not_met"


@pytest.mark.parametrize(
    ("data", "metadata"),
    [
        (
            {"exit_code": 1, "stdout": "", "stderr": "failed"},
            {"timed_out": False},
        ),
        (
            {"exit_code": -15, "stdout": "", "stderr": ""},
            {"timed_out": True},
        ),
    ],
)
def test_failed_verification_attempt_invalidates_earlier_evidence(tmp_path, data, metadata):
    state = _state_with_plan(tmp_path, PlanStatus.COMPLETED)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()
    first_call = ToolCall(
        id="check-1",
        name="run_command",
        arguments={"command": "pytest tests/first.py -q"},
    )
    policy.observe_tool_result(
        state,
        first_call,
        _successful_result(
            "check-1",
            "run_command",
            data={"exit_code": 0, "stdout": "passed", "stderr": ""},
            metadata={"timed_out": False},
        ),
    )
    second_call = ToolCall(
        id="check-2",
        name="run_command",
        arguments={"command": "pytest tests/second.py -q"},
    )
    policy.observe_tool_result(
        state,
        second_call,
        _successful_result(
            "check-2",
            "run_command",
            data=data,
            metadata=metadata,
        ),
    )

    decision = policy.evaluate_finish(state, _finish_request())

    assert decision.should_stop is False
    assert decision.error_type == "completion_requirements_not_met"


def test_policy_stops_for_user_cancellation(tmp_path):
    state = SessionState.new(tmp_path)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()

    decision = policy.evaluate(state, iterations=0, cancel_requested=True)

    assert decision.reason is TerminationReason.USER_CANCELLED


def test_policy_stops_when_context_is_exhausted(tmp_path):
    state = SessionState.new(tmp_path)
    state.context_statistics["exhausted"] = True
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()

    decision = policy.evaluate(state, iterations=0)

    assert decision.reason is TerminationReason.CONTEXT_EXHAUSTED


def test_policy_stops_at_total_timeout_without_sleeping(tmp_path):
    now = [100.0]
    policy = TerminationPolicy(
        total_timeout_seconds=5.0,
        clock=lambda: now[0],
    )
    policy.reset()
    now[0] = 105.0

    decision = policy.evaluate(SessionState.new(tmp_path), iterations=1)

    assert decision.reason is TerminationReason.TOTAL_TIMEOUT


def test_policy_has_no_total_timeout_by_default(tmp_path):
    now = [100.0]
    policy = TerminationPolicy(clock=lambda: now[0])
    policy.reset()
    now[0] = 100_000.0

    decision = policy.evaluate(SessionState.new(tmp_path), iterations=1)

    assert decision.should_stop is False


def test_policy_stops_after_consecutive_tool_errors(tmp_path):
    state = SessionState.new(tmp_path)
    policy = TerminationPolicy(max_consecutive_errors=3, clock=lambda: 10.0)
    policy.reset()
    for index in range(3):
        call = ToolCall(id=f"call-{index}", name="read_file", arguments={"path": "x"})
        policy.observe_tool_result(
            state,
            call,
            _failed_result(call.id, call.name),
        )

    decision = policy.evaluate(state, iterations=1)

    assert state.consecutive_error_count == 3
    assert decision.reason is TerminationReason.CONSECUTIVE_ERRORS


def test_successful_tool_resets_consecutive_error_count(tmp_path):
    state = SessionState.new(tmp_path)
    policy = TerminationPolicy(max_consecutive_errors=2, clock=lambda: 10.0)
    policy.reset()
    failed_call = ToolCall(id="failed", name="read_file", arguments={"path": "x"})
    policy.observe_tool_result(
        state,
        failed_call,
        _failed_result("failed", "read_file"),
    )
    success_call = ToolCall(id="success", name="read_file", arguments={"path": "x"})
    policy.observe_tool_result(
        state,
        success_call,
        _successful_result("success", "read_file", data={"content": "ok"}),
    )

    decision = policy.evaluate(state, iterations=1)

    assert state.consecutive_error_count == 0
    assert decision.should_stop is False


def test_policy_detects_repeated_action_with_canonical_arguments(tmp_path):
    state = SessionState.new(tmp_path)
    policy = TerminationPolicy(repeated_action_limit=2, clock=lambda: 10.0)
    policy.reset()
    policy.observe_action(ToolCall(id="one", name="echo", arguments={"first": 1, "second": 2}))
    policy.observe_action(ToolCall(id="two", name="echo", arguments={"second": 2, "first": 1}))

    decision = policy.evaluate(state, iterations=1)

    assert decision.reason is TerminationReason.REPEATED_ACTION


def test_different_action_resets_repetition_count(tmp_path):
    state = SessionState.new(tmp_path)
    policy = TerminationPolicy(repeated_action_limit=2, clock=lambda: 10.0)
    policy.reset()
    policy.observe_action(ToolCall(id="one", name="echo", arguments={"value": 1}))
    policy.observe_action(ToolCall(id="two", name="echo", arguments={"value": 2}))

    assert policy.evaluate(state, iterations=1).should_stop is False


def test_policy_stops_at_maximum_iterations(tmp_path):
    policy = TerminationPolicy(max_iterations=2, clock=lambda: 10.0)
    policy.reset()

    decision = policy.evaluate(SessionState.new(tmp_path), iterations=2)

    assert decision.reason is TerminationReason.MAX_ITERATIONS


def test_policy_creates_model_failure_decision():
    decision = TerminationPolicy().model_failure("provider unavailable")

    assert decision.reason is TerminationReason.MODEL_FAILURE
    assert decision.succeeded is False
    assert decision.message == "provider unavailable"


def test_policy_creates_sanitized_internal_error_decision():
    decision = TerminationPolicy().internal_error()

    assert decision.reason is TerminationReason.INTERNAL_ERROR
    assert decision.succeeded is False
    assert decision.message == "agent failed unexpectedly"


def test_policy_uses_deterministic_termination_precedence(tmp_path):
    now = [100.0]
    state = SessionState.new(tmp_path)
    state.context_statistics["exhausted"] = True
    state.consecutive_error_count = 3
    policy = TerminationPolicy(
        max_iterations=1,
        total_timeout_seconds=1.0,
        max_consecutive_errors=3,
        repeated_action_limit=1,
        clock=lambda: now[0],
    )
    policy.reset()
    policy.observe_action(ToolCall(id="one", name="echo", arguments={}))
    now[0] = 101.0

    decision = policy.evaluate(state, iterations=1, cancel_requested=True)

    assert decision.reason is TerminationReason.USER_CANCELLED
