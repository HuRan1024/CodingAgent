import json
from collections.abc import Mapping

from coding_agent.agent.controller import AgentController, LoopStopReason
from coding_agent.agent.termination import TerminationPolicy, TerminationReason
from coding_agent.models.fake import FakeModelProvider
from coding_agent.models.types import (
    AgentPhase,
    JsonValue,
    Message,
    MessageRole,
    ModelResponse,
    ToolCall,
    UsageInfo,
)
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolContext, ToolOutcome, ToolSpec
from coding_agent.tools.registry import ToolRegistry, ToolRuntime


class OrderedEchoTool:
    spec = ToolSpec(
        name="echo",
        description="Echo a value",
        parameters={
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    )

    def __init__(self) -> None:
        self.values: list[str] = []

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        value = arguments["value"]
        assert isinstance(value, str)
        self.values.append(value)
        return ToolOutcome(data={"echo": value})


class VerificationCommandTool:
    spec = ToolSpec(
        name="run_command",
        description="Return a successful verification command result",
        parameters={
            "type": "object",
            "properties": {"command": {"type": "string", "minLength": 1}},
            "required": ["command"],
            "additionalProperties": False,
        },
    )

    def __init__(self) -> None:
        self.commands: list[str] = []

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        command = arguments["command"]
        assert isinstance(command, str)
        self.commands.append(command)
        return ToolOutcome(
            data={"exit_code": 0, "stdout": "1 passed", "stderr": ""},
            metadata={"timed_out": False},
        )


class ExplodingRuntime(ToolRuntime):
    def execute(self, call):
        raise RuntimeError("sensitive controller detail")


def _response(message: Message) -> ModelResponse:
    return ModelResponse(
        message=message,
        finish_reason="tool_calls" if message.tool_calls else "stop",
        usage=UsageInfo(),
    )


def _plan_call(status: str = "in_progress", *, call_id: str = "plan-1") -> ToolCall:
    return ToolCall(
        id=call_id,
        name="update_plan",
        arguments={
            "items": [
                {
                    "id": "implement",
                    "description": "Implement the requested behavior",
                    "status": status,
                    "verification": "Run the focused test",
                }
            ]
        },
    )


def _finish_call(*, call_id: str = "finish-1") -> ToolCall:
    return ToolCall(
        id=call_id,
        name="finish_task",
        arguments={
            "summary": "Implemented the requested behavior",
            "verification": "Focused test passed",
            "limitations": "Full suite not run",
        },
    )


def _controller(
    tmp_path,
    responses,
    *,
    max_iterations: int = 20,
    extra_tools=(),
    runtime_type=ToolRuntime,
    termination_policy=None,
):
    tool = OrderedEchoTool()
    registry = ToolRegistry()
    registry.register(tool)
    for extra_tool in extra_tools:
        registry.register(extra_tool)
    provider = FakeModelProvider(responses)
    state = SessionState.new(tmp_path)
    controller = AgentController(
        provider=provider,
        runtime=runtime_type(registry, ToolContext.new(tmp_path)),
        state=state,
        max_iterations=max_iterations,
        termination_policy=termination_policy,
    )
    return controller, provider, tool, state


def test_agent_returns_ordered_tool_results_to_next_model_request(tmp_path) -> None:
    calls = [
        ToolCall(id="call-1", name="echo", arguments={"value": "first"}),
        ToolCall(id="call-2", name="echo", arguments={"value": "second"}),
    ]
    controller, provider, tool, state = _controller(
        tmp_path,
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call()],
                )
            ),
            _response(Message(role=MessageRole.ASSISTANT, content=None, tool_calls=calls)),
            _response(Message(role=MessageRole.ASSISTANT, content="observed")),
        ],
    )

    report = controller.run_task("inspect project")

    assert report.stop_reason is LoopStopReason.ASSISTANT_RESPONSE
    assert report.succeeded is False
    assert report.final_text == "observed"
    assert tool.values == ["first", "second"]
    assert len(provider.requests) == 3
    returned = provider.requests[2].messages[-2:]
    assert [message.role for message in returned] == [MessageRole.TOOL, MessageRole.TOOL]
    assert [message.tool_call_id for message in returned] == ["call-1", "call-2"]
    payloads = [json.loads(message.content) for message in returned]
    assert payloads == [
        {
            "call_id": "call-1",
            "tool_name": "echo",
            "success": True,
            "data": {"echo": "first"},
            "error": None,
            "metadata": {},
        },
        {
            "call_id": "call-2",
            "tool_name": "echo",
            "success": True,
            "data": {"echo": "second"},
            "error": None,
            "metadata": {},
        },
    ]
    assert state.messages[-1].content == "observed"
    assert state.phase is AgentPhase.FAILED
    schema_names = [schema["function"]["name"] for schema in provider.requests[0].tools]
    assert schema_names == ["echo", "update_plan", "finish_task"]


def test_agent_stops_at_iteration_limit_without_reporting_success(tmp_path) -> None:
    plan_response = _response(
        Message(
            role=MessageRole.ASSISTANT,
            content=None,
            tool_calls=[_plan_call()],
        )
    )
    action_response = _response(
        Message(
            role=MessageRole.ASSISTANT,
            content=None,
            tool_calls=[
                ToolCall(id="call-1", name="echo", arguments={"value": "x"})
            ],
        )
    )
    controller, provider, _, _ = _controller(
        tmp_path,
        [plan_response, action_response],
        max_iterations=2,
    )

    report = controller.run_task("loop")

    assert report.stop_reason is LoopStopReason.MAX_ITERATIONS
    assert report.succeeded is False
    assert report.iterations == 2
    assert len(provider.requests) == 2


def test_agent_converts_provider_exhaustion_to_model_error(tmp_path) -> None:
    controller, _, _, state = _controller(tmp_path, [])

    report = controller.run_task("inspect")

    assert report.stop_reason is LoopStopReason.MODEL_ERROR
    assert report.succeeded is False
    assert "no responses" in (report.error or "")
    assert state.consecutive_error_count == 1
    assert state.phase is AgentPhase.FAILED


def test_agent_rejects_execution_before_plan(tmp_path) -> None:
    controller, provider, tool, state = _controller(
        tmp_path,
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id="echo-1",
                            name="echo",
                            arguments={"value": "must not run"},
                        )
                    ],
                )
            ),
            _response(Message(role=MessageRole.ASSISTANT, content="stopped")),
        ],
    )

    report = controller.run_task("inspect project")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert report.succeeded is False
    assert tool.values == []
    returned = json.loads(provider.requests[1].messages[-1].content)
    assert returned["success"] is False
    assert returned["error"]["type"] == "plan_required"
    assert state.phase is AgentPhase.FAILED


def test_agent_rejects_finish_without_observed_verification_and_continues(
    tmp_path,
) -> None:
    controller, provider, _, state = _controller(
        tmp_path,
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call()],
                )
            ),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call("completed", call_id="plan-2")],
                )
            ),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_finish_call()],
                )
            ),
            _response(Message(role=MessageRole.ASSISTANT, content="cannot finish")),
        ],
    )

    report = controller.run_task("implement")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert report.succeeded is False
    returned = json.loads(provider.requests[3].messages[-1].content)
    assert returned["success"] is False
    assert returned["error"]["type"] == "completion_requirements_not_met"
    assert state.phase is AgentPhase.FAILED


def test_agent_finishes_after_completed_plan_and_successful_verification(
    tmp_path,
) -> None:
    verification_tool = VerificationCommandTool()
    controller, provider, _, state = _controller(
        tmp_path,
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call()],
                )
            ),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id="check-1",
                            name="run_command",
                            arguments={"command": "pytest -q"},
                        )
                    ],
                )
            ),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call("completed", call_id="plan-2")],
                )
            ),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_finish_call()],
                )
            ),
        ],
        extra_tools=(verification_tool,),
    )

    report = controller.run_task("implement")

    assert report.stop_reason is TerminationReason.SUCCESS
    assert report.succeeded is True
    assert report.summary == "Implemented the requested behavior"
    assert report.verification == "Focused test passed"
    assert report.limitations == "Full suite not run"
    assert report.iterations == 4
    assert verification_tool.commands == ["pytest -q"]
    assert len(provider.requests) == 4
    assert state.phase is AgentPhase.COMPLETED


def test_plain_assistant_text_never_reports_success(tmp_path) -> None:
    controller, _, _, state = _controller(
        tmp_path,
        [_response(Message(role=MessageRole.ASSISTANT, content="all done"))],
    )

    report = controller.run_task("implement")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert report.succeeded is False
    assert report.final_text == "all done"
    assert state.phase is AgentPhase.FAILED


def test_agent_cancel_stops_without_calling_model(tmp_path) -> None:
    controller, provider, _, state = _controller(tmp_path, [])
    controller.cancel()

    report = controller.run_task("implement")

    assert report.stop_reason is TerminationReason.USER_CANCELLED
    assert report.succeeded is False
    assert provider.requests == []
    assert state.phase is AgentPhase.CANCELLED


def test_agent_maps_unexpected_controller_failure_to_internal_error(tmp_path) -> None:
    controller, _, _, state = _controller(
        tmp_path,
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call()],
                )
            )
        ],
        runtime_type=ExplodingRuntime,
        termination_policy=TerminationPolicy(clock=lambda: 10.0),
    )

    report = controller.run_task("implement")

    assert report.stop_reason is TerminationReason.INTERNAL_ERROR
    assert report.succeeded is False
    assert report.error == "agent failed unexpectedly"
    assert "sensitive" not in report.error
    assert state.phase is AgentPhase.FAILED
