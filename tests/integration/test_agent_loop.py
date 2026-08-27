import json
from collections.abc import Mapping

from coding_agent.agent.controller import AgentController, LoopStopReason
from coding_agent.models.fake import FakeModelProvider
from coding_agent.models.types import (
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


def _response(message: Message) -> ModelResponse:
    return ModelResponse(
        message=message,
        finish_reason="tool_calls" if message.tool_calls else "stop",
        usage=UsageInfo(),
    )


def _controller(tmp_path, responses, *, max_iterations: int = 20):
    tool = OrderedEchoTool()
    registry = ToolRegistry()
    registry.register(tool)
    provider = FakeModelProvider(responses)
    state = SessionState.new(tmp_path)
    controller = AgentController(
        provider=provider,
        runtime=ToolRuntime(registry, ToolContext.new(tmp_path)),
        state=state,
        max_iterations=max_iterations,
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
            _response(Message(role=MessageRole.ASSISTANT, content=None, tool_calls=calls)),
            _response(Message(role=MessageRole.ASSISTANT, content="observed")),
        ],
    )

    report = controller.run_task("inspect project")

    assert report.stop_reason is LoopStopReason.ASSISTANT_RESPONSE
    assert report.succeeded is False
    assert report.final_text == "observed"
    assert tool.values == ["first", "second"]
    assert len(provider.requests) == 2
    returned = provider.requests[1].messages[-2:]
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


def test_agent_stops_at_iteration_limit_without_reporting_success(tmp_path) -> None:
    tool_call_response = _response(
        Message(
            role=MessageRole.ASSISTANT,
            content=None,
            tool_calls=[ToolCall(id="call-1", name="echo", arguments={"value": "x"})],
        )
    )
    controller, provider, _, _ = _controller(
        tmp_path,
        [tool_call_response, tool_call_response],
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
