"""UI-independent interaction boundary used by application frontends."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from coding_agent.interaction.types import InteractionDecision, InteractionRequest
from coding_agent.observability.events import AgentEvent


@runtime_checkable
class InteractionPort(Protocol):
    def show_event(self, event: AgentEvent) -> None:
        """Display or otherwise consume one sanitized live event."""
        ...

    def request(self, request: InteractionRequest) -> InteractionDecision:
        """Wait for and return the user's decision for one interaction request."""
        ...
