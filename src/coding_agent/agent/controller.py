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
from coding_agent.context.compactor import ContextCompactor
from coding_agent.context.manager import ContextPressure, ConversationManager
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
from coding_agent.presentation import (
    format_interaction_prompt,
    format_tool_call_invocation,
    format_tool_call_summary,
)
from coding_agent.session import ActiveTaskCheckpoint, SessionState, TaskSummary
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
_VERIFICATION_SUMMARY_CHARS = 1_200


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
        max_iterations: int = 60,
        termination_policy: TerminationPolicy | None = None,
        conversation_manager: ConversationManager | None = None,
        event_sink: EventSink | None = None,
        permission_gate: PermissionGate | None = None,
        context_compactor: ContextCompactor | None = None,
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
        self.context_compactor = context_compactor or ContextCompactor()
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
        self._completed_tool_call_ids: list[str] = []
        self._recent_action_signatures: list[str] = []
        self._automatic_recoveries: set[TerminationReason] = set()
        self._last_cycle_fingerprint: str | None = None
        self._manual_compaction_requested = False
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

    def request_context_compaction(self) -> None:
        self._manual_compaction_requested = True

    def compact_context_now(self) -> bool:
        """Compact an interrupted task while no worker is mutating its state."""
        if self.state.active_task_start_index is None:
            return False
        self._manual_compaction_requested = False
        self._compact_active_context(
            self.conversation_manager.build(self.state).messages,
            generate_semantic=False,
        )
        return True

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        if not isinstance(token, CancellationToken):
            raise TypeError("token must be CancellationToken")
        self._cancellation_token = token
        self.runtime.bind_cancellation_token(token)

    def bind_session_recorder(self, recorder: SessionRecorder) -> None:
        if not all(
            callable(getattr(recorder, method, None))
            for method in (
                "record_assistant",
                "record_plan",
                "record_tool_result",
                "record_context_checkpoint",
            )
        ):
            raise TypeError("recorder must implement SessionRecorder")
        self._session_recorder = recorder

    def run_task(self, task: str) -> TaskReport:
        resume_checkpoint = (
            self.state.active_checkpoint is not None
            and self.state.active_task_start_index is not None
            and _is_continuation_request(task)
        )
        finalization_task = (
            self.state.active_checkpoint.original_request
            if resume_checkpoint and self.state.active_checkpoint is not None
            else task
        )
        try:
            report = self._run_task(task, resume_checkpoint=resume_checkpoint)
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
        self._finalize_task(finalization_task, report)
        return report

    def _run_task(self, task: str, *, resume_checkpoint: bool = False) -> TaskReport:
        if self.permission_gate is not None:
            self.permission_gate.begin_task()
        resume_approved_plan = (
            self.permission_gate is not None
            and _is_continuation_request(task)
            and bool(self.state.current_plan)
            and self._has_durable_approval_for_current_plan()
        )
        if resume_checkpoint:
            checkpoint = self.state.active_checkpoint
            assert checkpoint is not None
            if resume_approved_plan:
                self.plan_manager.approve(self.plan_manager.structure_version)
        else:
            self._preserve_interrupted_task()
            if resume_approved_plan:
                self.plan_manager.approve(self.plan_manager.structure_version)
            else:
                self.plan_manager.reset()
        self.termination_policy.reset()
        self.state.consecutive_error_count = 0
        calibration = self.state.context_statistics.get("token_calibration_ratio")
        self.state.context_statistics = (
            {"token_calibration_ratio": calibration} if type(calibration) in (int, float) else {}
        )
        self.state.phase = AgentPhase.INITIALIZING
        self._machine = AgentStateMachine(AgentPhase.INITIALIZING)
        if resume_checkpoint:
            self.state.iteration_count = checkpoint.cycle_iteration
            self.state.execution_cycle = checkpoint.execution_cycle
            self.state.cumulative_iteration_count = checkpoint.cumulative_iterations
            self._files_changed = list(checkpoint.files_changed)
            self._verification_commands = list(checkpoint.verification_commands)
            self._verification_results = list(checkpoint.verification_results)
            self._completed_tool_call_ids = list(checkpoint.completed_tool_call_ids)
        else:
            self.state.iteration_count = 0
            self._files_changed.clear()
            self._verification_commands.clear()
            self._verification_results.clear()
            self._completed_tool_call_ids.clear()
            self._recent_action_signatures.clear()
            self.state.active_checkpoint = None
            self.state.execution_cycle = 1
            self.state.cumulative_iteration_count = 0
            self.state.active_task_start_index = len(self.state.messages)
            self._automatic_recoveries.clear()
            self._last_cycle_fingerprint = None
        self.state.messages.append(Message(role=MessageRole.USER, content=task))
        self._emit(
            EventKind.TASK_STARTED,
            {
                "task_start_index": self.state.active_task_start_index,
                "resumed_approved_plan": resume_approved_plan,
                "resumed_checkpoint": resume_checkpoint,
            },
        )
        self._transition(AgentPhase.PLANNING)
        resume_legacy_execution = (
            resume_checkpoint
            and self.permission_gate is None
            and bool(self.state.current_plan)
            and checkpoint.phase in {AgentPhase.EXECUTING, AgentPhase.VERIFYING}
        )
        if resume_approved_plan or resume_legacy_execution:
            if self.permission_gate is not None:
                self.permission_gate.allow_approved_plan()
            self._transition(AgentPhase.EXECUTING)

        while True:
            self._apply_manual_compaction_if_requested()
            decision = self._evaluate_cycle_boundary()
            if decision.should_stop:
                return self._terminate(decision)

            context_result = self.conversation_manager.build(self.state)
            self._emit(EventKind.CONTEXT_BUILT, self.state.context_statistics)
            if context_result.pressure is not ContextPressure.NORMAL:
                self._compact_active_context(context_result.messages)
                context_result = self.conversation_manager.build(self.state)
                self._emit(EventKind.CONTEXT_BUILT, self.state.context_statistics)
            context = context_result.messages
            decision = self._evaluate_cycle_boundary()
            if decision.should_stop:
                return self._terminate(decision)

            self.state.iteration_count += 1
            self.state.cumulative_iteration_count += 1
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
            estimated_prompt_tokens = context_result.statistics.get("estimated_tokens")
            if (
                type(estimated_prompt_tokens) is int
                and estimated_prompt_tokens > 0
                and response.usage.prompt_tokens > 0
            ):
                self.conversation_manager.observe_prompt_usage(
                    estimated_tokens=estimated_prompt_tokens,
                    actual_tokens=response.usage.prompt_tokens,
                )
                self.state.context_statistics["actual_prompt_tokens"] = response.usage.prompt_tokens
                self.state.context_statistics["token_calibration_ratio"] = round(
                    self.conversation_manager.token_calibration_ratio,
                    4,
                )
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
                action_signature = json.dumps(
                    {"name": call.name, "arguments": call.arguments},
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                self._recent_action_signatures.append(action_signature)
                self._recent_action_signatures = self._recent_action_signatures[-8:]
                decision = self._evaluate_limits(include_iteration_limit=False)
                if decision.should_stop:
                    return self._terminate(decision)

                self._emit(
                    EventKind.TOOL_CALL_STARTED,
                    {
                        "call_id": call.id,
                        "tool_name": call.name,
                        "summary": format_tool_call_summary(call.name, call.arguments),
                        "invocation": format_tool_call_invocation(call.name, call.arguments),
                        "interaction_prompt": format_interaction_prompt(
                            call.name,
                            call.arguments,
                        ),
                    },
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
                if result.call_id not in self._completed_tool_call_ids:
                    self._completed_tool_call_ids.append(result.call_id)
                self.termination_policy.observe_tool_result(self.state, call, result)
                self._record_task_evidence(call, result)

                if call.name == "finish_task" and result.success:
                    request = FinishRequest.from_mapping(call.arguments)
                    return self._complete(request)

                decision = self._evaluate_limits(include_iteration_limit=False)
                if decision.should_stop:
                    return self._terminate(decision)

            decision = self._evaluate_cycle_boundary()
            if decision.should_stop:
                return self._terminate(decision)

    def _compact_active_context(
        self,
        context: list[Message],
        *,
        generate_semantic: bool = True,
    ) -> None:
        self._emit(
            EventKind.CONTEXT_COMPACTION_STARTED,
            {
                "execution_cycle": self.state.execution_cycle,
                "iteration": self.state.iteration_count,
            },
        )
        previous = self.state.active_checkpoint
        semantic = (
            self._semantic_checkpoint(context)
            if generate_semantic
            else (
                None
                if previous is None
                else {
                    "design_decisions": previous.design_decisions,
                    "pending_items": previous.pending_items,
                    "next_action": previous.next_action,
                }
            )
        )
        target = self.state.context_statistics.get("compact_target_tokens")
        checkpoint = self.context_compactor.compact(
            self.state,
            files_changed=self._files_changed,
            verification_commands=self._verification_commands,
            verification_results=self._verification_results,
            completed_tool_call_ids=self._completed_tool_call_ids,
            semantic=semantic,
            target_tokens=target if isinstance(target, int) else None,
        )
        if self._session_recorder is not None:
            self._session_recorder.record_context_checkpoint(checkpoint)
        self.state.active_checkpoint = checkpoint
        self._emit(
            EventKind.CONTEXT_COMPACTED,
            {
                "compaction_count": checkpoint.compaction_count,
                "compacted_through_message_index": (checkpoint.compacted_through_message_index),
                "execution_cycle": checkpoint.execution_cycle,
                "mode": "hybrid" if semantic else "deterministic",
            },
        )

    def _semantic_checkpoint(self, context: list[Message]) -> dict[str, object] | None:
        prompt = Message(
            role=MessageRole.SYSTEM,
            content=(
                "你正在为一个中文编程任务压缩上下文。只返回 JSON 对象，且只能包含 "
                "design_decisions（字符串数组）、pending_items（字符串数组）和 "
                "next_action（字符串或 null）。不要声称文件、命令、验证或审批已经发生；"
                "这些事实由宿主程序单独保存。内容应简洁并保持中文。"
            ),
        )
        try:
            response = collect_response(
                self.provider,
                [prompt, *context],
                [],
                cancellation_token=self._cancellation_token,
            )
        except Exception:
            return None
        if response.message.tool_calls or not response.message.content:
            return None
        try:
            value = json.loads(response.message.content)
        except json.JSONDecodeError:
            return None
        if not isinstance(value, dict):
            return None
        allowed = {"design_decisions", "pending_items", "next_action"}
        if set(value) - allowed:
            value = {key: item for key, item in value.items() if key in allowed}
        try:
            probe = ActiveTaskCheckpoint(
                original_request="语义摘要校验",
                phase=AgentPhase.EXECUTING,
                design_decisions=value.get("design_decisions", []),
                pending_items=value.get("pending_items", []),
                next_action=value.get("next_action"),
            )
        except (TypeError, ValueError):
            return None
        return {
            "design_decisions": probe.design_decisions,
            "pending_items": probe.pending_items,
            "next_action": probe.next_action,
        }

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
            iterations=self.state.cumulative_iteration_count,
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
        if (
            decision.reason
            in {TerminationReason.CONSECUTIVE_ERRORS, TerminationReason.REPEATED_ACTION}
            and self.conversation_manager.capabilities is not None
            and decision.reason not in self._automatic_recoveries
        ):
            reason = decision.reason
            self._automatic_recoveries.add(reason)
            self._emit(
                EventKind.SAFETY_RECOVERY_STARTED,
                {"reason": reason.value, "execution_cycle": self.state.execution_cycle},
            )
            context = self.conversation_manager.build(self.state).messages
            self._compact_active_context(context)
            assert self.state.active_checkpoint is not None
            self.state.active_checkpoint.authoritative_facts.append(
                f"自动恢复约束：不得重复导致 {reason.value} 的相同动作。"
            )
            self.termination_policy.reset_safety_counters(self.state)
            return TerminationDecision.continue_running()
        return decision

    def _evaluate_cycle_boundary(self) -> TerminationDecision:
        decision = self._evaluate_limits(include_iteration_limit=True)
        if (
            decision.reason is TerminationReason.MAX_ITERATIONS
            and self.conversation_manager.capabilities is not None
        ):
            return self._roll_execution_cycle()
        return decision

    def _roll_execution_cycle(self) -> TerminationDecision:
        fingerprint = self._progress_fingerprint()
        if fingerprint == self._last_cycle_fingerprint:
            return TerminationDecision.stop(
                TerminationReason.NO_PROGRESS,
                message="连续两个执行周期没有观察到可靠进展",
            )
        self._last_cycle_fingerprint = fingerprint
        context_result = self.conversation_manager.build(self.state)
        self.state.execution_cycle += 1
        self.state.iteration_count = 0
        self._compact_active_context(context_result.messages)
        self._emit(
            EventKind.EXECUTION_CYCLE_STARTED,
            {
                "execution_cycle": self.state.execution_cycle,
                "cumulative_iterations": self.state.cumulative_iteration_count,
            },
        )
        return TerminationDecision.continue_running()

    def _progress_fingerprint(self) -> str:
        value = {
            "plan": [item.to_dict() for item in self.state.current_plan],
            "files_changed": self._files_changed,
            "verification_commands": self._verification_commands,
            "verification_results": self._verification_results,
            "recent_action_signatures": sorted(set(self._recent_action_signatures)),
            "recent_errors": (
                []
                if self.state.active_checkpoint is None
                else self.state.active_checkpoint.recent_errors
            ),
        }
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def _apply_manual_compaction_if_requested(self) -> None:
        if not self._manual_compaction_requested:
            return
        self._manual_compaction_requested = False
        if self.state.active_task_start_index is None:
            return
        self._compact_active_context(self.conversation_manager.build(self.state).messages)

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
            iterations=self.state.cumulative_iteration_count,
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
            serialized = _bounded_verification_result(result)
            if serialized not in self._verification_results:
                self._verification_results.append(serialized)
        elif call.name in {"list_directory", "read_file", "search_text"}:
            serialized = _bounded_verification_result(result)
            if serialized not in self._verification_results:
                self._verification_results.append(serialized)

    def _has_durable_approval_for_current_plan(self) -> bool:
        current_signature: str | None = None
        approved_signature: str | None = None
        for message in self.state.messages:
            if message.role is not MessageRole.TOOL or message.content is None:
                continue
            try:
                result = ToolResult.from_dict(json.loads(message.content))
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
            if not result.success or not isinstance(result.data, dict):
                continue
            if result.tool_name == "update_plan":
                items = result.data.get("items")
                if not isinstance(items, list):
                    continue
                next_signature = _plan_structure_signature(items)
                if approved_signature is not None and next_signature != current_signature:
                    approved_signature = None
                current_signature = next_signature
            elif result.tool_name == "submit_plan":
                approved_signature = (
                    current_signature if result.data.get("approved") is True else None
                )
        return approved_signature is not None and approved_signature == _plan_structure_signature(
            [item.to_dict() for item in self.state.current_plan]
        )

    def _preserve_interrupted_task(self) -> None:
        start = self.state.active_task_start_index
        if start is None:
            return
        checkpoint = self.state.active_checkpoint
        if (
            checkpoint is not None
            and self.state.task_summaries
            and self.state.task_summaries[-1].user_request == checkpoint.original_request
            and any(
                limitation.startswith("任务可从检查点继续：")
                for limitation in self.state.task_summaries[-1].limitations
            )
        ):
            self.state.active_task_start_index = None
            self.state.active_checkpoint = None
            return
        interrupted_messages = self.state.messages[start:]
        requests: list[str] = []
        for message in interrupted_messages:
            if message.role is not MessageRole.USER or message.content is None:
                continue
            if not requests or requests[-1] != message.content:
                requests.append(message.content)
        if not requests:
            self.state.active_task_start_index = None
            return
        user_request = requests[0]
        if len(requests) > 1:
            heading = (
                "\n中断前的补充要求：\n"
                if _contains_chinese(user_request)
                else "\nFollow-up requests before interruption:\n"
            )
            user_request += heading + "\n".join(f"- {request}" for request in requests[1:])
        durable_plan = json.dumps(
            [item.to_dict() for item in self.state.current_plan],
            ensure_ascii=False,
            sort_keys=True,
        )
        self.state.task_summaries.append(
            TaskSummary(
                user_request=user_request,
                result=(
                    (
                        "任务在完成前中断。上次可靠保存的计划为："
                        f"{durable_plan}。请从原始需求继续，先复核当前工作区；不要重复"
                        "之前的回复，也不要假定未记录的副作用已经成功。"
                    )
                    if _contains_chinese(user_request)
                    else (
                        "The task was interrupted before completion. The last durable plan was: "
                        f"{durable_plan}. Continue from the original request, inspect the "
                        "current workspace first, and do not repeat prior assistant prose or "
                        "assume an unrecorded side effect succeeded."
                    )
                ),
                files_changed=[],
                verification_commands=[],
                verification_results=[],
                limitations=[
                    (
                        "中断的工作必须根据当前工作区重新核验。"
                        if _contains_chinese(user_request)
                        else "Interrupted work must be revalidated against the current workspace."
                    )
                ],
            )
        )
        self.state.active_task_start_index = None
        self.state.active_checkpoint = None

    def _finalize_task(self, task: str, report: TaskReport) -> None:
        if self.permission_gate is not None:
            self.permission_gate.end_task()
        resumable = (
            not report.succeeded
            and report.stop_reason is not TerminationReason.ASSISTANT_RESPONSE
            and self.state.active_task_start_index is not None
        )
        if resumable:
            self._preserve_resume_checkpoint(
                persist=report.stop_reason is not TerminationReason.PERSISTENCE_ERROR
            )
            self.state.task_summaries.append(
                TaskSummary(
                    user_request=task,
                    result=(
                        report.error
                        or report.final_text
                        or f"任务结束原因：{report.stop_reason.value}"
                    ),
                    files_changed=self._files_changed,
                    verification_commands=self._verification_commands,
                    verification_results=self._verification_results,
                    limitations=[f"任务可从检查点继续：{report.stop_reason.value}"],
                )
            )
            self._emit(
                EventKind.TASK_TERMINATED,
                {
                    "reason": report.stop_reason.value,
                    "succeeded": False,
                    "iterations": report.iterations,
                    "resumable": True,
                },
            )
            return
        result = (
            report.summary
            or report.final_text
            or report.error
            or (
                f"任务结束原因：{report.stop_reason.value}"
                if _contains_chinese(task)
                else f"Task ended with {report.stop_reason.value}"
            )
        )
        limitations = (
            [report.limitations]
            if report.limitations
            else (
                []
                if report.succeeded
                else [
                    (
                        f"任务结束原因：{report.stop_reason.value}"
                        if _contains_chinese(task)
                        else f"Task ended with {report.stop_reason.value}"
                    )
                ]
            )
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
        self.state.active_checkpoint = None
        self._emit(
            EventKind.TASK_TERMINATED,
            {
                "reason": report.stop_reason.value,
                "succeeded": report.succeeded,
                "iterations": report.iterations,
                "resumable": False,
            },
        )

    def _preserve_resume_checkpoint(self, *, persist: bool) -> None:
        previous = self.state.active_checkpoint
        semantic = (
            None
            if previous is None
            else {
                "design_decisions": previous.design_decisions,
                "pending_items": previous.pending_items,
                "next_action": previous.next_action,
            }
        )
        checkpoint = self.context_compactor.compact(
            self.state,
            files_changed=self._files_changed,
            verification_commands=self._verification_commands,
            verification_results=self._verification_results,
            completed_tool_call_ids=self._completed_tool_call_ids,
            semantic=semantic,
            target_tokens=1,
        )
        checkpoint.phase = AgentPhase.EXECUTING if self.state.current_plan else AgentPhase.PLANNING
        self.state.active_checkpoint = checkpoint
        if persist and self._session_recorder is not None:
            self._session_recorder.record_context_checkpoint(checkpoint)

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


def _is_continuation_request(task: str) -> bool:
    normalized = " ".join(task.casefold().split())
    if len(normalized) > 120:
        return False
    return any(
        marker in normalized for marker in ("继续", "接着", "恢复上次", "continue", "resume")
    )


def _contains_chinese(value: str) -> bool:
    return any("\u4e00" <= character <= "\u9fff" for character in value)


def _plan_structure_signature(items: list[object]) -> str | None:
    structure: list[dict[str, object]] = []
    for item in items:
        if not isinstance(item, dict):
            return None
        if not all(isinstance(item.get(key), str) for key in ("id", "description", "verification")):
            return None
        structure.append(
            {
                "id": item["id"],
                "description": item["description"],
                "verification": item["verification"],
            }
        )
    return json.dumps(
        structure,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _bounded_verification_result(result: ToolResult) -> str:
    serialized = json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True)
    if len(serialized) <= _VERIFICATION_SUMMARY_CHARS:
        return serialized
    half = (_VERIFICATION_SUMMARY_CHARS - 32) // 2
    return f"{serialized[:half]}…[已截断 {len(serialized)} 字符]…{serialized[-half:]}"
