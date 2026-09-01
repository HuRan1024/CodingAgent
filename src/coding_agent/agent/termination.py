"""Centralized success requirements and deterministic task termination."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from coding_agent.models.types import PlanStatus, ToolCall
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolResult
from coding_agent.tools.control import FinishRequest


class TerminationReason(StrEnum):
    SUCCESS = "success"
    USER_CANCELLED = "user_cancelled"
    CONTEXT_EXHAUSTED = "context_exhausted"
    TOTAL_TIMEOUT = "total_timeout"
    CONSECUTIVE_ERRORS = "consecutive_errors"
    REPEATED_ACTION = "repeated_action"
    NO_PROGRESS = "no_progress"
    MAX_ITERATIONS = "max_iterations"
    MODEL_FAILURE = "model_failure"
    MODEL_ERROR = "model_failure"
    PERSISTENCE_ERROR = "persistence_error"
    PERSISTENCE_AMBIGUOUS = "persistence_ambiguous"
    INTERNAL_ERROR = "internal_error"
    ASSISTANT_RESPONSE = "assistant_response"


@dataclass(frozen=True, slots=True)
class TerminationDecision:
    should_stop: bool
    reason: TerminationReason | None = None
    succeeded: bool = False
    error_type: str | None = None
    message: str | None = None

    def __post_init__(self) -> None:
        if self.should_stop != (self.reason is not None):
            raise ValueError("stopping decisions require exactly one reason")
        if self.succeeded != (self.reason is TerminationReason.SUCCESS):
            raise ValueError("only success termination may report succeeded")

    @classmethod
    def continue_running(
        cls,
        *,
        error_type: str | None = None,
        message: str | None = None,
    ) -> TerminationDecision:
        return cls(
            should_stop=False,
            error_type=error_type,
            message=message,
        )

    @classmethod
    def stop(
        cls,
        reason: TerminationReason,
        *,
        message: str | None = None,
    ) -> TerminationDecision:
        return cls(
            should_stop=True,
            reason=reason,
            succeeded=reason is TerminationReason.SUCCESS,
            message=message,
        )


class TerminationPolicy:
    _READ_ONLY_VERIFICATION_TOOLS = {
        "list_directory",
        "read_file",
        "search_text",
    }
    _MUTATING_TOOLS = {"write_file", "replace_text"}

    def __init__(
        self,
        *,
        max_iterations: int = 60,
        total_timeout_seconds: float | None = None,
        max_consecutive_errors: int = 3,
        repeated_action_limit: int = 3,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_iterations = self._require_positive_int(max_iterations, "max_iterations")
        self.max_consecutive_errors = self._require_positive_int(
            max_consecutive_errors, "max_consecutive_errors"
        )
        self.repeated_action_limit = self._require_positive_int(
            repeated_action_limit, "repeated_action_limit"
        )
        if total_timeout_seconds is not None:
            if type(total_timeout_seconds) not in (int, float):
                raise TypeError("total_timeout_seconds must be numeric or None")
            if not math.isfinite(total_timeout_seconds) or total_timeout_seconds <= 0:
                raise ValueError("total_timeout_seconds must be finite and positive")
        if not callable(clock):
            raise TypeError("clock must be callable")
        self.total_timeout_seconds = (
            None if total_timeout_seconds is None else float(total_timeout_seconds)
        )
        self._clock = clock
        self._started_at = 0.0
        self._last_action_signature: str | None = None
        self._repeated_action_count = 0
        self._verification_call_ids: list[str] = []
        self.reset()

    @staticmethod
    def _require_positive_int(value: object, name: str) -> int:
        if type(value) is not int:
            raise TypeError(f"{name} must be an integer")
        if value <= 0:
            raise ValueError(f"{name} must be positive")
        return value

    def reset(self) -> None:
        self._started_at = self._clock()
        self._last_action_signature = None
        self._repeated_action_count = 0
        self._verification_call_ids.clear()

    def reset_safety_counters(self, state: SessionState) -> None:
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")
        state.consecutive_error_count = 0
        self._last_action_signature = None
        self._repeated_action_count = 0

    def observe_action(self, call: ToolCall) -> None:
        signature = json.dumps(
            {"name": call.name, "arguments": call.arguments},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        if signature == self._last_action_signature:
            self._repeated_action_count += 1
        else:
            self._last_action_signature = signature
            self._repeated_action_count = 1

    def observe_tool_result(
        self,
        state: SessionState,
        call: ToolCall,
        result: ToolResult,
    ) -> None:
        if result.success:
            state.consecutive_error_count = 0
        else:
            state.consecutive_error_count += 1
            if call.name in self._READ_ONLY_VERIFICATION_TOOLS | {"run_command"}:
                self._verification_call_ids.clear()
            return

        if call.id != result.call_id or call.name != result.tool_name:
            return
        if call.name in self._MUTATING_TOOLS:
            self._verification_call_ids.clear()
            return
        if call.name in self._READ_ONLY_VERIFICATION_TOOLS:
            self._verification_call_ids.append(call.id)
            return
        if call.name != "run_command":
            return
        if not isinstance(result.data, dict):
            return
        exit_code = result.data.get("exit_code")
        timed_out = result.metadata.get("timed_out")
        if type(exit_code) is int and exit_code == 0 and timed_out is False:
            self._verification_call_ids.append(call.id)
        else:
            self._verification_call_ids.clear()

    def evaluate_finish(
        self,
        state: SessionState,
        request: FinishRequest,
    ) -> TerminationDecision:
        plan_complete = bool(state.current_plan) and all(
            item.status is PlanStatus.COMPLETED for item in state.current_plan
        )
        if plan_complete and self._verification_call_ids:
            return TerminationDecision.stop(
                TerminationReason.SUCCESS,
                message=request.summary,
            )
        return TerminationDecision.continue_running(
            error_type="completion_requirements_not_met",
            message=(
                "task completion requires a nonempty completed plan and "
                "observed verification evidence"
            ),
        )

    def evaluate(
        self,
        state: SessionState,
        *,
        iterations: int,
        cancel_requested: bool = False,
    ) -> TerminationDecision:
        if cancel_requested:
            return TerminationDecision.stop(TerminationReason.USER_CANCELLED)
        if state.context_statistics.get("exhausted") is True:
            return TerminationDecision.stop(TerminationReason.CONTEXT_EXHAUSTED)
        if (
            self.total_timeout_seconds is not None
            and self._clock() - self._started_at >= self.total_timeout_seconds
        ):
            return TerminationDecision.stop(TerminationReason.TOTAL_TIMEOUT)
        if state.consecutive_error_count >= self.max_consecutive_errors:
            return TerminationDecision.stop(TerminationReason.CONSECUTIVE_ERRORS)
        if self._repeated_action_count >= self.repeated_action_limit:
            return TerminationDecision.stop(TerminationReason.REPEATED_ACTION)
        if iterations >= self.max_iterations:
            return TerminationDecision.stop(TerminationReason.MAX_ITERATIONS)
        return TerminationDecision.continue_running()

    def model_failure(self, message: str) -> TerminationDecision:
        return TerminationDecision.stop(
            TerminationReason.MODEL_FAILURE,
            message=message,
        )

    def internal_error(self) -> TerminationDecision:
        return TerminationDecision.stop(
            TerminationReason.INTERNAL_ERROR,
            message="agent failed unexpectedly",
        )
