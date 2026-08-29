"""Validated task-phase transitions for the agent controller."""

from __future__ import annotations

from coding_agent.models.types import AgentPhase


class InvalidTransition(ValueError):
    """Raised when a task phase change is not part of the lifecycle."""


_ACTIVE_PHASES = {
    AgentPhase.INITIALIZING,
    AgentPhase.PLANNING,
    AgentPhase.EXECUTING,
    AgentPhase.VERIFYING,
    AgentPhase.WAITING_FOR_USER,
}

_ALLOWED_TRANSITIONS: dict[AgentPhase, set[AgentPhase]] = {
    AgentPhase.INITIALIZING: {AgentPhase.PLANNING},
    AgentPhase.PLANNING: {
        AgentPhase.EXECUTING,
        AgentPhase.WAITING_FOR_USER,
    },
    AgentPhase.EXECUTING: {
        AgentPhase.PLANNING,
        AgentPhase.VERIFYING,
        AgentPhase.WAITING_FOR_USER,
    },
    AgentPhase.VERIFYING: {
        AgentPhase.EXECUTING,
        AgentPhase.WAITING_FOR_USER,
        AgentPhase.COMPLETED,
    },
    AgentPhase.WAITING_FOR_USER: {
        AgentPhase.PLANNING,
        AgentPhase.EXECUTING,
        AgentPhase.VERIFYING,
    },
    AgentPhase.COMPLETED: set(),
    AgentPhase.FAILED: set(),
    AgentPhase.CANCELLED: set(),
}
for _phase in _ACTIVE_PHASES:
    _ALLOWED_TRANSITIONS[_phase].update({AgentPhase.FAILED, AgentPhase.CANCELLED})


class AgentStateMachine:
    def __init__(self, phase: AgentPhase | str) -> None:
        self._phase = AgentPhase(phase)

    @property
    def phase(self) -> AgentPhase:
        return self._phase

    def transition_to(self, target: AgentPhase | str) -> AgentPhase:
        target_phase = AgentPhase(target)
        if target_phase not in _ALLOWED_TRANSITIONS[self._phase]:
            raise InvalidTransition(
                f"invalid agent phase transition: {self._phase.value} -> {target_phase.value}"
            )
        self._phase = target_phase
        return self._phase
