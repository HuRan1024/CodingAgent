"""Synchronous plan, execute, verify loop with reliable termination."""

from __future__ import annotations

import json
from dataclasses import dataclass

from coding_agent.agent.state import AgentStateMachine
from coding_agent.agent.termination import (
    TerminationDecision,
    TerminationPolicy,
    TerminationReason,
)
from coding_agent.models.base import ModelProvider
from coding_agent.models.types import AgentPhase, JsonValue, Message, MessageRole, ToolCall
from coding_agent.planning.manager import PlanManager
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolError, ToolResult
from coding_agent.tools.control import FinishRequest, FinishTaskTool, UpdatePlanTool
from coding_agent.tools.registry import ToolRuntime

LoopStopReason = TerminationReason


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
        self.max_iterations = self.termination_policy.max_iterations
        self.plan_manager = PlanManager(state)
        self._register_control_tools()
        self._machine = AgentStateMachine(AgentPhase.INITIALIZING)
        self._cancel_requested = False

    def _register_control_tools(self) -> None:
        for name in ("update_plan", "finish_task"):
            if self.runtime.registry.get(name) is not None:
                raise ValueError(f"runtime already contains reserved control tool {name!r}")
        self.runtime.registry.register(UpdatePlanTool(self.plan_manager))
        self.runtime.registry.register(FinishTaskTool())

    def cancel(self) -> None:
        self._cancel_requested = True

    def run_task(self, task: str) -> TaskReport:
        try:
            return self._run_task(task)
        except Exception:
            return self._terminate(self.termination_policy.internal_error())

    def _run_task(self, task: str) -> TaskReport:
        self.plan_manager.reset()
        self.termination_policy.reset()
        self.state.iteration_count = 0
        self.state.consecutive_error_count = 0
        self.state.phase = AgentPhase.INITIALIZING
        self._machine = AgentStateMachine(AgentPhase.INITIALIZING)

        decision = self._evaluate_limits(include_iteration_limit=True)
        if decision.should_stop:
            return self._terminate(decision)

        self.state.messages.append(Message(role=MessageRole.USER, content=task))
        self._transition(AgentPhase.PLANNING)

        while True:
            decision = self._evaluate_limits(include_iteration_limit=True)
            if decision.should_stop:
                return self._terminate(decision)

            self.state.iteration_count += 1
            try:
                response = self.provider.complete(
                    self.state.messages,
                    self.runtime.schemas(),
                )
            except Exception as exc:
                self.state.consecutive_error_count += 1
                return self._terminate(
                    self.termination_policy.model_failure(str(exc))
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

                result = self._execute_call(call)
                self._append_tool_result(result)
                self.termination_policy.observe_tool_result(self.state, call, result)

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
            cancel_requested=self._cancel_requested,
        )
        if (
            not include_iteration_limit
            and decision.reason is TerminationReason.MAX_ITERATIONS
        ):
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
        }:
            self._transition(target)
        if decision.reason is TerminationReason.USER_CANCELLED:
            self._cancel_requested = False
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
        self.state.phase = self._machine.transition_to(target)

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
