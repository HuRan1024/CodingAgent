import json
from collections.abc import Mapping

from coding_agent.agent.controller import AgentController, LoopStopReason
from coding_agent.agent.termination import TerminationPolicy, TerminationReason
from coding_agent.cancellation import CancellationToken
from coding_agent.context.manager import ConversationManager
from coding_agent.models.base import ModelProviderError
from coding_agent.models.capabilities import ModelCapabilities
from coding_agent.models.fake import FakeModelProvider
from coding_agent.models.streaming import (
    finish_event,
    reasoning_delta,
    text_delta,
    tool_delta,
    tool_start,
    usage_event,
)
from coding_agent.models.types import (
    AgentPhase,
    JsonValue,
    Message,
    MessageRole,
    ModelResponse,
    PlanItem,
    PlanStatus,
    ToolCall,
    UsageInfo,
)
from coding_agent.observability.events import EventKind, RecordingEventSink
from coding_agent.session import ActiveTaskCheckpoint, SessionState, TaskSummary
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


class RecordingWriteTool:
    spec = ToolSpec(
        name="write_file",
        description="Record a successful file write",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "minLength": 1},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    )

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        path = arguments["path"]
        assert isinstance(path, str)
        return ToolOutcome(data={"path": path})


class ExplodingRuntime(ToolRuntime):
    def execute(self, call):
        raise RuntimeError("sensitive controller detail")


class InterruptOnceProvider:
    def __init__(self, response: ModelResponse) -> None:
        self.response = response
        self.calls = 0
        self.requests: list[list[Message]] = []

    def stream(self, messages, tools, cancellation_token):
        self.requests.append([Message.from_dict(message.to_dict()) for message in messages])
        self.calls += 1
        if self.calls == 1:
            raise KeyboardInterrupt
        if self.response.message.content is not None:
            yield text_delta(self.response.message.content)
        yield finish_event(self.response.finish_reason)
        yield usage_event(self.response.usage)


class FailingAfterDeltaProvider:
    def stream(self, messages, tools, cancellation_token):
        yield text_delta("partial draft")
        raise ModelProviderError("server_error", retryable=True)


class CancellingAfterDeltaProvider:
    def stream(
        self,
        messages,
        tools,
        cancellation_token: CancellationToken,
    ):
        yield text_delta("partial draft")
        cancellation_token.cancel()
        raise ModelProviderError("cancelled", retryable=False)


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


def test_controller_compacts_active_task_and_continues_same_task(tmp_path) -> None:
    capabilities = ModelCapabilities(context_window_tokens=16_384, max_output_tokens=1_024)
    provider = FakeModelProvider(
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content="冗长的执行分析" * 4_000,
                    tool_calls=[_plan_call()],
                )
            ),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=json.dumps(
                        {
                            "design_decisions": ["保留现有架构"],
                            "pending_items": ["继续实现功能"],
                            "next_action": "执行下一计划步骤",
                        },
                        ensure_ascii=False,
                    ),
                )
            ),
            _response(Message(role=MessageRole.ASSISTANT, content="已继续处理")),
        ],
        capabilities=capabilities,
    )
    registry = ToolRegistry()
    runtime = ToolRuntime(registry, ToolContext.new(tmp_path))
    state = SessionState.new(tmp_path)
    events = RecordingEventSink()
    controller = AgentController(
        provider=provider,
        runtime=runtime,
        state=state,
        conversation_manager=ConversationManager(capabilities=capabilities),
        event_sink=events,
    )

    report = controller.run_task("实现一个较复杂的网页游戏")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert state.active_checkpoint is None
    checkpoint_events = [
        event for event in events.events if event["kind"] == EventKind.CONTEXT_COMPACTED.value
    ]
    assert checkpoint_events
    assert provider.requests[1].tools == ()
    final_context = "\n".join(message.content or "" for message in provider.requests[2].messages)
    assert "保留现有架构" in final_context
    assert "冗长的执行分析" not in final_context


def test_dynamic_context_rolls_iteration_limit_into_next_execution_cycle(tmp_path) -> None:
    capabilities = ModelCapabilities(context_window_tokens=16_384, max_output_tokens=1_024)
    provider = FakeModelProvider(
        [
            _response(Message(role=MessageRole.ASSISTANT, content=None, tool_calls=[_plan_call()])),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=json.dumps(
                        {
                            "design_decisions": ["保持当前实现"],
                            "pending_items": ["继续下一周期"],
                            "next_action": "继续执行",
                        },
                        ensure_ascii=False,
                    ),
                )
            ),
            _response(Message(role=MessageRole.ASSISTANT, content="第二周期继续完成")),
        ],
        capabilities=capabilities,
    )
    state = SessionState.new(tmp_path)
    events = RecordingEventSink()
    controller = AgentController(
        provider=provider,
        runtime=ToolRuntime(ToolRegistry(), ToolContext.new(tmp_path)),
        state=state,
        max_iterations=1,
        conversation_manager=ConversationManager(capabilities=capabilities),
        event_sink=events,
    )

    report = controller.run_task("完成跨周期任务")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert report.iterations == 2
    assert state.execution_cycle == 2
    assert state.cumulative_iteration_count == 2
    assert any(event["kind"] == EventKind.EXECUTION_CYCLE_STARTED.value for event in events.events)


def test_dynamic_context_recovers_once_from_consecutive_tool_errors(tmp_path) -> None:
    capabilities = ModelCapabilities(context_window_tokens=16_384, max_output_tokens=1_024)
    provider = FakeModelProvider(
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[ToolCall(id="bad-1", name="missing_tool", arguments={})],
                )
            ),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=json.dumps(
                        {
                            "pending_items": ["改用可用工具"],
                            "next_action": "继续执行",
                        },
                        ensure_ascii=False,
                    ),
                )
            ),
            _response(Message(role=MessageRole.ASSISTANT, content="已从工具错误中恢复")),
        ],
        capabilities=capabilities,
    )
    events = RecordingEventSink()
    controller = AgentController(
        provider=provider,
        runtime=ToolRuntime(ToolRegistry(), ToolContext.new(tmp_path)),
        state=SessionState.new(tmp_path),
        termination_policy=TerminationPolicy(max_consecutive_errors=1),
        conversation_manager=ConversationManager(capabilities=capabilities),
        event_sink=events,
    )

    report = controller.run_task("完成任务")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert any(event["kind"] == EventKind.SAFETY_RECOVERY_STARTED.value for event in events.events)


def test_two_unchanged_execution_cycles_stop_as_no_progress(tmp_path) -> None:
    capabilities = ModelCapabilities(context_window_tokens=16_384, max_output_tokens=1_024)
    provider = FakeModelProvider(
        [
            _response(Message(role=MessageRole.ASSISTANT, content=None, tool_calls=[_plan_call()])),
            _response(Message(role=MessageRole.ASSISTANT, content="{}")),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call(call_id="plan-2")],
                )
            ),
        ],
        capabilities=capabilities,
    )
    controller = AgentController(
        provider=provider,
        runtime=ToolRuntime(ToolRegistry(), ToolContext.new(tmp_path)),
        state=SessionState.new(tmp_path),
        max_iterations=1,
        conversation_manager=ConversationManager(capabilities=capabilities),
    )

    report = controller.run_task("避免无进展循环")

    assert report.stop_reason is TerminationReason.NO_PROGRESS
    assert report.iterations == 2


def _controller(
    tmp_path,
    responses,
    *,
    max_iterations: int = 20,
    extra_tools=(),
    runtime_type=ToolRuntime,
    termination_policy=None,
    conversation_manager=None,
    event_sink=None,
    state=None,
):
    tool = OrderedEchoTool()
    registry = ToolRegistry()
    registry.register(tool)
    for extra_tool in extra_tools:
        registry.register(extra_tool)
    provider = FakeModelProvider(responses)
    state = state or SessionState.new(tmp_path)
    controller_arguments = {
        "provider": provider,
        "runtime": runtime_type(registry, ToolContext.new(tmp_path)),
        "state": state,
        "max_iterations": max_iterations,
        "termination_policy": termination_policy,
    }
    if conversation_manager is not None:
        controller_arguments["conversation_manager"] = conversation_manager
    if event_sink is not None:
        controller_arguments["event_sink"] = event_sink
    controller = AgentController(
        **controller_arguments,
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
            tool_calls=[ToolCall(id="call-1", name="echo", arguments={"value": "x"})],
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
    assert len(state.task_summaries) == 1
    assert "no responses" in state.task_summaries[0].result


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
    event_sink = RecordingEventSink()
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
        event_sink=event_sink,
    )

    report = controller.run_task("implement")

    assert report.stop_reason is TerminationReason.SUCCESS
    assert report.succeeded is True
    assert report.summary == "Implemented the requested behavior"
    assert report.verification == "Focused test passed"
    assert report.limitations == "Full suite not run"
    command_started = next(
        event
        for event in event_sink.events
        if event["kind"] == EventKind.TOOL_CALL_STARTED.value
        and event["data"]["tool_name"] == "run_command"
    )
    assert command_started["data"]["invocation"] == "$ pytest -q"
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


def test_controller_emits_stream_deltas_and_commits_only_assembled_message(tmp_path) -> None:
    sink = RecordingEventSink()
    controller, _, _, state = _controller(
        tmp_path,
        [
            [
                reasoning_delta("reasoning"),
                text_delta("streamed "),
                text_delta("answer"),
                finish_event("stop"),
                usage_event(UsageInfo(prompt_tokens=3, completion_tokens=2, total_tokens=5)),
            ]
        ],
        event_sink=sink,
    )

    report = controller.run_task("stream response")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert report.final_text == "streamed answer"
    assistant_messages = [
        message for message in state.messages if message.role is MessageRole.ASSISTANT
    ]
    assert len(assistant_messages) == 1
    assert assistant_messages[0].reasoning_content == "reasoning"
    stream_events = [
        event for event in sink.events if event["kind"] == EventKind.MODEL_STREAM_EVENT.value
    ]
    assert [event["data"]["kind"] for event in stream_events] == [
        "reasoning_delta",
        "text_delta",
        "text_delta",
        "finish",
        "usage",
    ]


def test_controller_executes_two_interleaved_streamed_tool_calls(tmp_path) -> None:
    controller, _, tool, state = _controller(
        tmp_path,
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call()],
                )
            ),
            [
                tool_start(index=0, call_id="call-1", name="echo"),
                tool_delta(index=0, arguments_delta='{"value":"first"}'),
                tool_start(index=1, call_id="call-2", name="echo"),
                tool_delta(index=1, arguments_delta='{"value":'),
                tool_delta(index=1, arguments_delta='"second"}'),
                finish_event("tool_calls"),
            ],
            [text_delta("done"), finish_event("stop")],
        ],
    )

    report = controller.run_task("call both tools")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert tool.values == ["first", "second"]
    assistant = next(
        message
        for message in state.messages
        if message.role is MessageRole.ASSISTANT
        and [call.name for call in message.tool_calls] == ["echo", "echo"]
    )
    assert [call.id for call in assistant.tool_calls] == ["call-1", "call-2"]


def test_controller_discards_partial_message_when_stream_fails(tmp_path) -> None:
    registry = ToolRegistry()
    registry.register(OrderedEchoTool())
    state = SessionState.new(tmp_path)
    controller = AgentController(
        provider=FailingAfterDeltaProvider(),
        runtime=ToolRuntime(registry, ToolContext.new(tmp_path)),
        state=state,
    )

    report = controller.run_task("stream failure")

    assert report.stop_reason is TerminationReason.MODEL_FAILURE
    assert [message.role for message in state.messages] == [MessageRole.USER]
    assert all("partial draft" not in (message.content or "") for message in state.messages)


def test_controller_retries_one_incomplete_model_turn_without_executing_partial_tool(
    tmp_path,
) -> None:
    sink = RecordingEventSink()
    controller, provider, tool, state = _controller(
        tmp_path,
        [
            [
                tool_start(index=0, call_id="partial-1", name="echo"),
                tool_delta(index=0, arguments_delta='{"value":"never executed'),
            ],
            [text_delta("recovered response"), finish_event("stop")],
        ],
        event_sink=sink,
    )

    report = controller.run_task("recover an incomplete model turn")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert report.final_text == "recovered response"
    assert len(provider.requests) == 2
    assert tool.values == []
    assert [message.content for message in state.messages] == [
        "recover an incomplete model turn",
        "recovered response",
    ]
    retry_events = [event for event in sink.events if event["kind"] == EventKind.MODEL_RETRY.value]
    assert [event["data"] for event in retry_events] == [
        {
            "attempt": 1,
            "next_attempt": 2,
            "max_attempts": 2,
            "error_type": "incomplete_stream",
        }
    ]


def test_interrupted_task_is_summarized_without_replaying_old_assistant_text(
    tmp_path,
) -> None:
    state = SessionState.new(tmp_path)
    state.messages.extend(
        [
            Message(role=MessageRole.USER, content="创建一个可在浏览器运行的 2048 游戏"),
            Message(
                role=MessageRole.ASSISTANT,
                content="这段旧回复不应在恢复后重复进入上下文。",
            ),
        ]
    )
    state.active_task_start_index = 0
    state.current_plan.append(
        PlanItem(
            id="step-1",
            description="实现游戏核心逻辑",
            status=PlanStatus.IN_PROGRESS,
            verification="检查移动和合并规则",
        )
    )
    controller, provider, _, _ = _controller(
        tmp_path,
        [_response(Message(role=MessageRole.ASSISTANT, content="我会先核验当前文件。"))],
        conversation_manager=ConversationManager(),
        state=state,
    )

    controller.run_task("继续")

    context_text = "\n".join(message.content or "" for message in provider.requests[0].messages)
    assert "创建一个可在浏览器运行的 2048 游戏" in context_text
    assert "实现游戏核心逻辑" in context_text
    assert "这段旧回复不应在恢复后重复进入上下文" not in context_text
    assert "继续" in context_text


def test_failed_task_keeps_a_durable_checkpoint_for_explicit_resume(tmp_path) -> None:
    state = SessionState.new(tmp_path)
    controller = AgentController(
        provider=FailingAfterDeltaProvider(),
        runtime=ToolRuntime(ToolRegistry(), ToolContext.new(tmp_path)),
        state=state,
    )

    report = controller.run_task("继续实现较长的网页游戏任务")

    assert report.stop_reason is TerminationReason.MODEL_FAILURE
    assert state.active_task_start_index == 0
    assert state.active_checkpoint is not None
    assert state.active_checkpoint.original_request == "继续实现较长的网页游戏任务"


def test_explicit_continue_resumes_checkpoint_without_resetting_plan(tmp_path) -> None:
    capabilities = ModelCapabilities(context_window_tokens=16_384, max_output_tokens=1_024)
    state = SessionState.new(tmp_path)
    plan = PlanItem(
        id="step-1",
        description="实现滑动与合并规则",
        status=PlanStatus.IN_PROGRESS,
        verification="验证四个方向的移动结果",
    )
    state.messages.extend(
        [
            Message(role=MessageRole.USER, content="实现一个完整的 2048 网页游戏"),
            Message(role=MessageRole.ASSISTANT, content="中断前的旧回复不应重新发送"),
        ]
    )
    state.current_plan = [plan]
    state.active_task_start_index = 0
    state.active_checkpoint = ActiveTaskCheckpoint(
        original_request="实现一个完整的 2048 网页游戏",
        phase=AgentPhase.EXECUTING,
        plan=[plan],
        execution_cycle=2,
        cycle_iteration=4,
        cumulative_iterations=64,
        compacted_through_message_index=2,
        compaction_count=1,
        design_decisions=["保留浏览器原生实现"],
        pending_items=["完成计分与重开"],
        next_action="继续实现核心逻辑",
    )
    provider = FakeModelProvider(
        [_response(Message(role=MessageRole.ASSISTANT, content="已从检查点继续"))],
        capabilities=capabilities,
    )
    controller = AgentController(
        provider=provider,
        runtime=ToolRuntime(ToolRegistry(), ToolContext.new(tmp_path)),
        state=state,
        conversation_manager=ConversationManager(capabilities=capabilities),
    )

    report = controller.run_task("继续")

    context_text = "\n".join(message.content or "" for message in provider.requests[0].messages)
    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert "实现一个完整的 2048 网页游戏" in context_text
    assert "保留浏览器原生实现" in context_text
    assert "完成计分与重开" in context_text
    assert "中断前的旧回复不应重新发送" not in context_text
    assert "实现滑动与合并规则" in context_text


def test_controller_stops_after_one_incomplete_stream_retry(tmp_path) -> None:
    sink = RecordingEventSink()
    controller, provider, tool, state = _controller(
        tmp_path,
        [
            [text_delta("first discarded draft")],
            [text_delta("second discarded draft")],
            [text_delta("must not run"), finish_event("stop")],
        ],
        event_sink=sink,
    )

    report = controller.run_task("stop after bounded retry")

    assert report.stop_reason is TerminationReason.MODEL_FAILURE
    assert len(provider.requests) == 2
    assert provider.remaining_responses == 1
    assert tool.values == []
    assert [message.role for message in state.messages] == [MessageRole.USER]
    assert sum(event["kind"] == EventKind.MODEL_RETRY.value for event in sink.events) == 1


def test_controller_cancels_stream_without_committing_partial_message(tmp_path) -> None:
    registry = ToolRegistry()
    registry.register(OrderedEchoTool())
    state = SessionState.new(tmp_path)
    controller = AgentController(
        provider=CancellingAfterDeltaProvider(),
        runtime=ToolRuntime(registry, ToolContext.new(tmp_path)),
        state=state,
    )

    report = controller.run_task("cancel stream")

    assert report.stop_reason is TerminationReason.USER_CANCELLED
    assert [message.role for message in state.messages] == [MessageRole.USER]
    assert state.phase is AgentPhase.CANCELLED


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


def test_controller_sends_summary_instead_of_previous_raw_task(tmp_path) -> None:
    state = SessionState.new(tmp_path)
    state.messages.extend(
        [
            Message(role=MessageRole.USER, content="previous request"),
            Message(role=MessageRole.ASSISTANT, content="private old raw detail"),
        ]
    )
    state.task_summaries.append(
        TaskSummary(
            user_request="previous request",
            result="previous task result",
        )
    )
    controller, provider, _, state = _controller(
        tmp_path,
        [_response(Message(role=MessageRole.ASSISTANT, content="current response"))],
        conversation_manager=ConversationManager(max_context_chars=4_000),
        state=state,
    )

    report = controller.run_task("current request")

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    sent_contents = [message.content or "" for message in provider.requests[0].messages]
    assert any("previous task result" in content for content in sent_contents)
    assert "current request" in sent_contents
    assert all("private old raw detail" not in content for content in sent_contents)
    assert state.messages[1].content == "private old raw detail"


def test_controller_records_one_typed_summary_with_evidence(tmp_path) -> None:
    verification_tool = VerificationCommandTool()
    write_tool = RecordingWriteTool()
    controller, _, _, state = _controller(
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
                            id="write-1",
                            name="write_file",
                            arguments={
                                "path": "src/example.py",
                                "content": "value = 1\n",
                            },
                        )
                    ],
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
        extra_tools=(verification_tool, write_tool),
    )

    report = controller.run_task("implement")

    assert report.succeeded is True
    assert len(state.task_summaries) == 1
    summary = state.task_summaries[0]
    assert isinstance(summary, TaskSummary)
    assert summary.user_request == "implement"
    assert summary.result == "Implemented the requested behavior"
    assert summary.files_changed == ["src/example.py"]
    assert summary.verification_commands == ["pytest -q"]
    assert len(summary.verification_results) == 1
    assert '"exit_code": 0' in summary.verification_results[0]
    assert "1 passed" in summary.verification_results[0]
    assert summary.limitations == ["Full suite not run"]
    assert state.active_task_start_index is None


def test_controller_emits_ordered_lifecycle_events(tmp_path) -> None:
    event_sink = RecordingEventSink()
    controller, _, _, _ = _controller(
        tmp_path,
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call()],
                )
            ),
            _response(Message(role=MessageRole.ASSISTANT, content="stopped")),
        ],
        event_sink=event_sink,
    )

    controller.run_task("implement")

    kinds = [event["kind"] for event in event_sink.events]
    expected = [
        EventKind.TASK_STARTED.value,
        EventKind.STATE_TRANSITION.value,
        EventKind.CONTEXT_BUILT.value,
        EventKind.MODEL_CALL_STARTED.value,
        EventKind.MODEL_CALL_COMPLETED.value,
        EventKind.TOOL_CALL_STARTED.value,
        EventKind.PLAN_UPDATED.value,
        EventKind.TOOL_CALL_COMPLETED.value,
        EventKind.CONTEXT_BUILT.value,
        EventKind.MODEL_CALL_STARTED.value,
        EventKind.MODEL_CALL_COMPLETED.value,
        EventKind.STATE_TRANSITION.value,
        EventKind.TASK_TERMINATED.value,
    ]
    cursor = 0
    for kind in kinds:
        if cursor < len(expected) and kind == expected[cursor]:
            cursor += 1
    assert cursor == len(expected)
    model_completed = next(
        event
        for event in event_sink.events
        if event["kind"] == EventKind.MODEL_CALL_COMPLETED.value
    )
    assert isinstance(model_completed["data"]["duration_ms"], int)
    assert model_completed["data"]["duration_ms"] >= 0
    tool_completed = next(
        event for event in event_sink.events if event["kind"] == EventKind.TOOL_CALL_COMPLETED.value
    )
    tool_started = next(
        event for event in event_sink.events if event["kind"] == EventKind.TOOL_CALL_STARTED.value
    )
    assert tool_started["data"]["summary"] == "更新计划"
    assert tool_completed["data"]["metadata"] == {}
    assert tool_completed["data"]["error"] is None


def test_keyboard_interrupt_cancels_task_and_session_remains_reusable(
    tmp_path,
) -> None:
    registry = ToolRegistry()
    registry.register(OrderedEchoTool())
    state = SessionState.new(tmp_path)
    provider = InterruptOnceProvider(
        _response(Message(role=MessageRole.ASSISTANT, content="second response"))
    )
    controller = AgentController(
        provider=provider,
        runtime=ToolRuntime(registry, ToolContext.new(tmp_path)),
        state=state,
    )

    first_report = controller.run_task("first request")
    second_report = controller.run_task("second request")

    assert first_report.stop_reason is TerminationReason.USER_CANCELLED
    assert first_report.succeeded is False
    assert second_report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert second_report.final_text == "second response"
    assert provider.calls == 2
    assert len(state.task_summaries) == 2
    assert [summary.user_request for summary in state.task_summaries] == [
        "first request",
        "second request",
    ]
    assert state.active_task_start_index is None
