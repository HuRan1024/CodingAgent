"""Minimal synchronous model/tool loop without completion semantics."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum

from coding_agent.models.base import ModelProvider
from coding_agent.models.types import AgentPhase, Message, MessageRole
from coding_agent.session import SessionState
from coding_agent.tools.registry import ToolRuntime


class LoopStopReason(StrEnum):
    ASSISTANT_RESPONSE = "assistant_response"
    MAX_ITERATIONS = "max_iterations"
    MODEL_ERROR = "model_error"


@dataclass(frozen=True, slots=True)
class TaskReport:
    stop_reason: LoopStopReason
    iterations: int
    final_text: str | None = None
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        return False


class AgentController:
    def __init__(
        self,
        *,
        provider: ModelProvider,
        runtime: ToolRuntime,
        state: SessionState,
        max_iterations: int = 20,
    ) -> None:
        if type(max_iterations) is not int:
            raise TypeError("max_iterations must be an integer")
        if max_iterations <= 0:
            raise ValueError("max_iterations must be positive")
        self.provider = provider
        self.runtime = runtime
        self.state = state
        self.max_iterations = max_iterations

    def run_task(self, task: str) -> TaskReport:
        self.state.messages.append(Message(role=MessageRole.USER, content=task))
        self.state.phase = AgentPhase.EXECUTING
        for iteration in range(1, self.max_iterations + 1):
            self.state.iteration_count += 1
            try:
                response = self.provider.complete(
                    self.state.messages,
                    self.runtime.schemas(),
                )
            except Exception as exc:
                self.state.consecutive_error_count += 1
                return TaskReport(
                    stop_reason=LoopStopReason.MODEL_ERROR,
                    iterations=iteration,
                    error=str(exc),
                )
            self.state.consecutive_error_count = 0
            self.state.messages.append(response.message)
            if response.message.tool_calls:
                for call in response.message.tool_calls:
                    result = self.runtime.execute(call)
                    self.state.messages.append(
                        Message(
                            role=MessageRole.TOOL,
                            content=json.dumps(
                                result.to_dict(), ensure_ascii=False, sort_keys=True
                            ),
                            tool_call_id=call.id,
                        )
                    )
                continue
            return TaskReport(
                stop_reason=LoopStopReason.ASSISTANT_RESPONSE,
                iterations=iteration,
                final_text=response.message.content,
            )
        return TaskReport(
            stop_reason=LoopStopReason.MAX_ITERATIONS,
            iterations=self.max_iterations,
        )
