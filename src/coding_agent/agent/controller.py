"""Synchronous plan, execute, verify loop with reliable termination."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from coding_agent.agent.state import AgentStateMachine
from coding_agent.agent.termination import (
    TerminationDecision,
    TerminationPolicy,
    TerminationReason,
)
from coding_agent.cancellation import CancellationToken
from coding_agent.context.manager import ConversationManager
from coding_agent.models.base import ModelProvider, ModelProviderError, collect_response
from coding_agent.models.streaming import ModelStreamEvent
from coding_agent.models.types import AgentPhase, JsonValue, Message, MessageRole, ToolCall
from coding_agent.observability.events import (
    AgentEvent,
    EventKind,
    EventSink,
    NullEventSink,
    emit_safely,
)
from coding_agent.permissions.gate import PermissionAction, PermissionGate
from coding_agent.persistence.recorder import SessionRecorder, SessionRecordingError
from coding_agent.planning.manager import PlanManager
from coding_agent.session import SessionState, TaskSummary
from coding_agent.tools.base import ToolError, ToolResult
from coding_agent.tools.control import (
    AskUserTool,
    FinishRequest,
    FinishTaskTool,
    SubmitPlanTool,
    UpdatePlanTool,
)
from coding_agent.tools.registry import ToolRuntime

LoopStopReason = TerminationReason
_MAX_INCOMPLETE_STREAM_ATTEMPTS = 2


@dataclass(frozen=True, slots=True)
class TaskReport:
    stop_reason: TerminationReason
    iterations: int
    final_text: str | None = None
    error: str | None = None
    summary: str | None = None
    verification: str | None = None
    limitations: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.stop_reason is TerminationReason.SUCCESS


class AgentController:
    def __init__(
        self,
        *,
        provider: ModelProvider,
        runtime: ToolRuntime,
        state: SessionState,
        max_iterations: int = 20,
        termination_policy: TerminationPolicy | None = None,
        conversation_manager: ConversationManager | None = None,
        event_sink: EventSink | None = None,
        permission_gate: PermissionGate | None = None,
    ) -> None:
        if type(max_iterations) is not int:
            raise TypeError("max_iterations must be an integer")
        if max_iterations <= 0:
            raise ValueError("max_iterations must be positive")
        self.provider = provider
        self.runtime = runtime
        self.state = state
        self.termination_policy = termination_policy or TerminationPolicy(
            max_iterations=max_iterations
        )
        self.conversation_manager = conversation_manager or ConversationManager()
        self.event_sink = event_sink or NullEventSink()
        self.max_iterations = self.termination_policy.max_iterations
        self.plan_manager = PlanManager(state)
        if permission_gate is not None and not isinstance(permission_gate, PermissionGate):
            raise TypeError("permission_gate must be PermissionGate or None")
        if permission_gate is not None:
            if (
                runtime.permission_gate is not None
                and runtime.permission_gate is not permission_gate
            ):
                raise ValueError("runtime already uses a different permission gate")
            runtime.bind_permission_gate(permission_gate)
        self.permission_gate = permission_gate
        self._register_control_tools()
        self._machine = AgentStateMachine(AgentPhase.INITIALIZING)
        self._cancellation_token = CancellationToken()
        self.runtime.bind_cancellation_token(self._cancellation_token)
        self._files_changed: list[str] = []
        self._verification_commands: list[str] = []
        self._verification_results: list[str] = []
        self._session_recorder: SessionRecorder | None = None

    def _register_control_tools(self) -> None:
        names = ["update_plan", "finish_task"]
        if self.permission_gate is not None:
            names[1:1] = ["submit_plan", "ask_user"]
        for name in names:
            if self.runtime.registry.get(name) is not None:
                raise ValueError(f"runtime already contains reserved control tool {name!r}")
        self.runtime.registry.register(UpdatePlanTool(self.plan_manager))
        if self.permission_gate is not None:
            broker = self.permission_gate.broker
            self.runtime.registry.register(
                SubmitPlanTool(self.plan_manager, broker, self.state.session_id)
            )
            self.runtime.registry.register(AskUserTool(broker, self.state.session_id))
        self.runtime.registry.register(FinishTaskTool())

    def cancel(self) -> None:
        self._cancellation_token.cancel()

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        if not isinstance(token, CancellationToken):
            raise TypeError("token must be CancellationToken")
        self._cancellation_token = token
        self.runtime.bind_cancellation_token(token)

    def bind_session_recorder(self, recorder: SessionRecorder) -> None:
        if not all(
            callable(getattr(recorder, method, None))
            for method in ("record_assistant", "record_plan", "record_tool_result")
        ):
            raise TypeError("recorder must implement SessionRecorder")
        self._session_recorder = recorder

    def run_task(self, task: str) -> TaskReport:
        try:
            report = self._run_task(task)
        except KeyboardInterrupt:
            report = self._terminate(TerminationDecision.stop(TerminationReason.USER_CANCELLED))
        except SessionRecordingError as exc:
            report = self._terminate(
                TerminationDecision.stop(
                    TerminationReason.PERSISTENCE_ERROR,
                    message=str(exc),
                )
            )
        except Exception:
            report = self._terminate(self.termination_policy.internal_error())
        self._finalize_task(task, report)
        return report

    def _run_task(self, task: str) -> TaskReport:
        if self.permission_gate is not None:
            self.permission_gate.begin_task()
        self.plan_manager.reset()
        self.termination_policy.reset()
        self.state.iteration_count = 0
        self.state.consecutive_error_count = 0
        self.state.context_statistics = {}
        self.state.phase = AgentPhase.INITIALIZING
        self._machine = AgentStateMachine(AgentPhase.INITIALIZING)
        self._files_changed.clear()
        self._verification_commands.clear()
        self._verification_results.clear()

        self.state.active_task_start_index = len(self.state.messages)
        self.state.messages.append(Message(role=MessageRole.USER, content=task))
        self._emit(
            EventKind.TASK_STARTED,
            {"task_start_index": self.state.active_task_start_index},
        )
        self._transition(AgentPhase.PLANNING)

        while True:
            decision = self._evaluate_limits(include_iteration_limit=True)
            if decision.should_stop:
                return self._terminate(decision)

            context = self.conversation_manager.build_context(self.state)
            self._emit(EventKind.CONTEXT_BUILT, self.state.context_statistics)
            decision = self._evaluate_limits(include_iteration_limit=True)
            if decision.should_stop:
                return self._terminate(decision)

            self.state.iteration_count += 1
            model_attempt = 1
            while True:
                self._emit(
                    EventKind.MODEL_CALL_STARTED,
                    {
                        "iteration": self.state.iteration_count,
                        "message_count": len(context),
                        "attempt": model_attempt,
                    },
                )
                model_started_at = time.monotonic()
                try:
                    response = collect_response(
                        self.provider,
                        context,
                        self.runtime.schemas(),
                        cancellation_token=self._cancellation_token,
                        on_event=self._emit_model_stream_event,
                    )
                    break
                except KeyboardInterrupt:
                    self._emit(
                        EventKind.MODEL_CALL_FAILED,
                        {
                            "iteration": self.state.iteration_count,
                            "error_type": "KeyboardInterrupt",
                        },
                    )
                    raise
                except Exception as exc:
                    error_type = (
                        exc.error_type
                        if isinstance(exc, ModelProviderError)
                        else type(exc).__name__
                    )
                    can_retry_incomplete = (
                        isinstance(exc, ModelProviderError)
                        and exc.error_type == "incomplete_stream"
                        and model_attempt < _MAX_INCOMPLETE_STREAM_ATTEMPTS
                        and not self._cancellation_token.cancelled
                    )
                    if can_retry_incomplete:
                        self._emit(
                            EventKind.MODEL_RETRY,
                            {
                                "attempt": model_attempt,
                                "next_attempt": model_attempt + 1,
                                "max_attempts": _MAX_INCOMPLETE_STREAM_ATTEMPTS,
                                "error_type": exc.error_type,
                            },
                        )
                        model_attempt += 1
                        continue
                    self.state.consecutive_error_count += 1
                    self._emit(
                        EventKind.MODEL_CALL_FAILED,
                        {
                            "iteration": self.state.iteration_count,
                            "error_type": error_type,
                        },
                    )
                    if self._cancellation_token.cancelled or (
                        isinstance(exc, ModelProviderError) and exc.error_type == "cancelled"
                    ):
                        return self._terminate(
                            TerminationDecision.stop(TerminationReason.USER_CANCELLED)
                        )
                    return self._terminate(self.termination_policy.model_failure(str(exc)))

            usage = response.usage.to_dict()
            self.state.context_statistics["api_usage"] = usage
            if self._session_recorder is not None:
                self._session_recorder.record_assistant(response.message)
            self._emit(
                EventKind.MODEL_CALL_COMPLETED,
                {
                    "iteration": self.state.iteration_count,
                    "duration_ms": round((time.monotonic() - model_started_at) * 1000),
                    "finish_reason": response.finish_reason,
                    "usage": usage,
                    "tool_call_count": len(response.message.tool_calls),
                },
            )
            self.state.messages.append(response.message)
            decision = self._evaluate_limits(include_iteration_limit=False)
            if decision.should_stop:
                return self._terminate(decision)

            if not response.message.tool_calls:
                text_decision = TerminationDecision.stop(
                    TerminationReason.ASSISTANT_RESPONSE,
                    message=response.message.content,
                )
                return self._terminate(
                    text_decision,
                    final_text=response.message.content,
                )

            for call in response.message.tool_calls:
                decision = self._evaluate_limits(include_iteration_limit=False)
                if decision.should_stop:
                    return self._terminate(decision)

                self.termination_policy.observe_action(call)
                decision = self._evaluate_limits(include_iteration_limit=False)
                if decision.should_stop:
                    return self._terminate(decision)

                self._emit(
                    EventKind.TOOL_CALL_STARTED,
                    {"call_id": call.id, "tool_name": call.name},
                )
                result = self._execute_call(call)
                if call.name == "update_plan" and result.success:
                    if self._session_recorder is not None:
                        self._session_recorder.record_plan(self.state.current_plan)
                    self._emit(
                        EventKind.PLAN_UPDATED,
                        {"items": [item.to_dict() for item in self.state.current_plan]},
                    )
                self._emit(
                    EventKind.TOOL_CALL_COMPLETED,
                    {
                        "call_id": call.id,
                        "tool_name": call.name,
                        "success": result.success,
                        "error": (result.error.to_dict() if result.error is not None else None),
                        "metadata": result.metadata,
                        "result": result.to_dict(),
                    },
                )
                self._append_tool_result(result)
                if (
                    result.error is not None
                    and result.error.type == TerminationReason.PERSISTENCE_AMBIGUOUS.value
                ):
                    return self._terminate(
                        TerminationDecision.stop(
                            TerminationReason.PERSISTENCE_AMBIGUOUS,
                            message=result.error.message,
                        )
                    )
                if self._session_recorder is not None:
                    self._session_recorder.record_tool_result(result)
                self.termination_policy.observe_tool_result(self.state, call, result)
                self._record_task_evidence(call, result)

                if call.name == "finish_task" and result.success:
                    request = FinishRequest.from_mapping(call.arguments)
                    return self._complete(request)

                decision = self._evaluate_limits(include_iteration_limit=False)
                if decision.should_stop:
                    return self._terminate(decision)

            decision = self._evaluate_limits(include_iteration_limit=True)
            if decision.should_stop:
                return self._terminate(decision)

    def _execute_call(self, call: ToolCall) -> ToolResult:
        if self.permission_gate is not None:
            return self._execute_permissioned_call(call)
        return self._execute_legacy_call(call)

    def _execute_legacy_call(self, call: ToolCall) -> ToolResult:
        if self._machine.phase is AgentPhase.PLANNING and call.name not in {
            "update_plan",
            "finish_task",
        }:
            return self._failure_result(
                call,
                "plan_required",
                "create a valid plan before using execution tools",
                {"phase": self._machine.phase.value},
            )

        result = self.runtime.execute(call)
        if call.name == "update_plan" and result.success:
            if self._machine.phase is AgentPhase.PLANNING:
                self._transition(AgentPhase.EXECUTING)
            return result
        if call.name != "finish_task" or not result.success:
            return result

        request = FinishRequest.from_mapping(call.arguments)
        if self._machine.phase is AgentPhase.PLANNING:
            decision = self.termination_policy.evaluate_finish(self.state, request)
            return self._completion_rejection(call, decision)

        self._transition(AgentPhase.VERIFYING)
        decision = self.termination_policy.evaluate_finish(self.state, request)
        if decision.should_stop:
            return result
        self._transition(AgentPhase.EXECUTING)
        return self._completion_rejection(call, decision)

    def _execute_permissioned_call(self, call: ToolCall) -> ToolResult:
        assert self.permission_gate is not None
        waiting = call.name in {"submit_plan", "ask_user"}
        if not waiting:
            evaluation = self.permission_gate.evaluate(call, self.runtime.context)
            waiting = evaluation.action is PermissionAction.ASK

        previous_phase = self._machine.phase
        if waiting:
            self._transition(AgentPhase.WAITING_FOR_USER)
        result = self.runtime.execute(call)

        if result.error is not None and result.error.type == "interaction_cancelled":
            self._cancellation_token.cancel()
            return result

        if call.name == "submit_plan" and result.success:
            approved = result.data.get("approved") is True
            if approved:
                self.permission_gate.allow_approved_plan()
                self._transition(AgentPhase.EXECUTING)
            else:
                self.permission_gate.return_to_base_mode()
                self._transition(AgentPhase.PLANNING)
            return result

        if waiting:
            self._transition(previous_phase)

        if call.name == "update_plan" and result.success:
            if not self.plan_manager.is_approved:
                self.permission_gate.return_to_base_mode()
                if self._machine.phase is AgentPhase.EXECUTING:
                    self._transition(AgentPhase.PLANNING)
            return result

        if call.name != "finish_task" or not result.success:
            return result

        request = FinishRequest.from_mapping(call.arguments)
        if self._machine.phase is AgentPhase.PLANNING:
            decision = self.termination_policy.evaluate_finish(self.state, request)
            return self._completion_rejection(call, decision)

        self._transition(AgentPhase.VERIFYING)
        decision = self.termination_policy.evaluate_finish(self.state, request)
        if decision.should_stop:
            return result
        self._transition(AgentPhase.EXECUTING)
        return self._completion_rejection(call, decision)

    def _complete(self, request: FinishRequest) -> TaskReport:
        self._transition(AgentPhase.COMPLETED)
        return TaskReport(
            stop_reason=TerminationReason.SUCCESS,
            iterations=self.state.iteration_count,
            summary=request.summary,
            verification=request.verification,
            limitations=request.limitations,
        )

    def _evaluate_limits(self, *, include_iteration_limit: bool) -> TerminationDecision:
        decision = self.termination_policy.evaluate(
            self.state,
            iterations=self.state.iteration_count,
            cancel_requested=self._cancellation_token.cancelled,
        )
        if not include_iteration_limit and decision.reason is TerminationReason.MAX_ITERATIONS:
            return TerminationDecision.continue_running()
        return decision

    def _terminate(
        self,
        decision: TerminationDecision,
        *,
        final_text: str | None = None,
    ) -> TaskReport:
        target = (
            AgentPhase.CANCELLED
            if decision.reason is TerminationReason.USER_CANCELLED
            else AgentPhase.FAILED
        )
        if self._machine.phase in {
            AgentPhase.INITIALIZING,
            AgentPhase.PLANNING,
            AgentPhase.EXECUTING,
            AgentPhase.VERIFYING,
            AgentPhase.WAITING_FOR_USER,
        }:
            self._transition(target)
        if decision.reason is TerminationReason.USER_CANCELLED:
            self.bind_cancellation_token(CancellationToken())
        return TaskReport(
            stop_reason=decision.reason or TerminationReason.INTERNAL_ERROR,
            iterations=self.state.iteration_count,
            final_text=final_text,
            error=(
                None
                if decision.reason is TerminationReason.ASSISTANT_RESPONSE
                else decision.message
            ),
        )

    def _transition(self, target: AgentPhase) -> None:
        previous = self._machine.phase
        self.state.phase = self._machine.transition_to(target)
        self._emit(
            EventKind.STATE_TRANSITION,
            {"from": previous.value, "to": self.state.phase.value},
        )

    def _append_tool_result(self, result: ToolResult) -> None:
        self.state.messages.append(
            Message(
                role=MessageRole.TOOL,
                content=json.dumps(
                    result.to_dict(),
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                tool_call_id=result.call_id,
            )
        )

    def _record_task_evidence(self, call: ToolCall, result: ToolResult) -> None:
        if result.success and call.name in {"write_file", "replace_text"}:
            path = call.arguments.get("path")
            if isinstance(path, str) and path not in self._files_changed:
                self._files_changed.append(path)

        if call.name == "run_command":
            command = call.arguments.get("command")
            if isinstance(command, str) and command not in self._verification_commands:
                self._verification_commands.append(command)
            serialized = json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True)
            if serialized not in self._verification_results:
                self._verification_results.append(serialized)
        elif call.name in {"list_directory", "read_file", "search_text"}:
            serialized = json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True)
            if serialized not in self._verification_results:
                self._verification_results.append(serialized)

    def _finalize_task(self, task: str, report: TaskReport) -> None:
        if self.permission_gate is not None:
            self.permission_gate.end_task()
        result = (
            report.summary
            or report.final_text
            or report.error
            or f"Task ended with {report.stop_reason.value}"
        )
        limitations = (
            [report.limitations]
            if report.limitations
            else ([] if report.succeeded else [f"Task ended with {report.stop_reason.value}"])
        )
        self.state.task_summaries.append(
            TaskSummary(
                user_request=task,
                result=result,
                files_changed=self._files_changed,
                verification_commands=self._verification_commands,
                verification_results=self._verification_results,
                limitations=limitations,
            )
        )
        self.state.active_task_start_index = None
        self._emit(
            EventKind.TASK_TERMINATED,
            {
                "reason": report.stop_reason.value,
                "succeeded": report.succeeded,
                "iterations": report.iterations,
            },
        )

    def _emit(self, kind: EventKind, data: dict[str, JsonValue]) -> None:
        emit_safely(
            self.event_sink,
            AgentEvent.now(
                kind,
                session_id=self.state.session_id,
                data=data,
            ),
        )

    def _emit_model_stream_event(self, event: ModelStreamEvent) -> None:
        self._emit(EventKind.MODEL_STREAM_EVENT, event.to_dict())

    @staticmethod
    def _completion_rejection(
        call: ToolCall,
        decision: TerminationDecision,
    ) -> ToolResult:
        return AgentController._failure_result(
            call,
            decision.error_type or "completion_requirements_not_met",
            decision.message or "task completion requirements were not met",
            {},
        )

    @staticmethod
    def _failure_result(
        call: ToolCall,
        error_type: str,
        message: str,
        details: dict[str, JsonValue],
    ) -> ToolResult:
        return ToolResult(
            call_id=call.id,
            tool_name=call.name,
            success=False,
            error=ToolError(type=error_type, message=message, details=details),
        )
