"""Serializable in-process session state."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from os import PathLike
from uuid import UUID, uuid4

from coding_agent.models.types import (
    AgentPhase,
    JsonValue,
    Message,
    PlanItem,
    _clone_json_value,
    _coerce_enum,
    _ensure_json_value,
    _require_exact_keys,
    _require_mapping,
    _require_nonempty_string,
    _require_nonnegative_int,
)


@dataclass(slots=True)
class SessionState:
    session_id: str
    workspace_root: str
    messages: list[Message] = field(default_factory=list)
    task_summaries: list[dict[str, JsonValue]] = field(default_factory=list)
    current_plan: list[PlanItem] = field(default_factory=list)
    phase: AgentPhase = AgentPhase.INITIALIZING
    iteration_count: int = 0
    consecutive_error_count: int = 0
    context_statistics: dict[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.session_id = _require_nonempty_string(
            self.session_id, "SessionState.session_id"
        )
        try:
            parsed_session_id = UUID(self.session_id)
        except ValueError as exc:
            raise ValueError("SessionState.session_id must be a UUID") from exc
        if str(parsed_session_id) != self.session_id:
            raise ValueError("SessionState.session_id must use canonical UUID form")

        self.workspace_root = _require_nonempty_string(
            self.workspace_root, "SessionState.workspace_root"
        )
        if not isinstance(self.messages, list) or any(
            not isinstance(message, Message) for message in self.messages
        ):
            raise TypeError("SessionState.messages must be a list of Message values")
        if not isinstance(self.task_summaries, list) or any(
            not isinstance(summary, dict) for summary in self.task_summaries
        ):
            raise TypeError("SessionState.task_summaries must be a list of dictionaries")
        for index, summary in enumerate(self.task_summaries):
            _ensure_json_value(summary, f"SessionState.task_summaries[{index}]")
        if not isinstance(self.current_plan, list) or any(
            not isinstance(item, PlanItem) for item in self.current_plan
        ):
            raise TypeError("SessionState.current_plan must be a list of PlanItem values")
        self.phase = _coerce_enum(self.phase, AgentPhase, "SessionState.phase")
        self.iteration_count = _require_nonnegative_int(
            self.iteration_count, "SessionState.iteration_count"
        )
        self.consecutive_error_count = _require_nonnegative_int(
            self.consecutive_error_count, "SessionState.consecutive_error_count"
        )
        if not isinstance(self.context_statistics, dict):
            raise TypeError("SessionState.context_statistics must be a dictionary")
        _ensure_json_value(
            self.context_statistics, "SessionState.context_statistics"
        )

    @classmethod
    def new(
        cls,
        workspace_root: str | PathLike[str],
        *,
        phase: AgentPhase | str = AgentPhase.INITIALIZING,
    ) -> SessionState:
        path = os.fspath(workspace_root)
        if not isinstance(path, str):
            raise TypeError("workspace_root must resolve to a string path")
        return cls(
            session_id=str(uuid4()),
            workspace_root=path,
            phase=phase,
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "session_id": self.session_id,
            "workspace_root": self.workspace_root,
            "messages": [message.to_dict() for message in self.messages],
            "task_summaries": [
                _clone_json_value(summary) for summary in self.task_summaries
            ],
            "current_plan": [item.to_dict() for item in self.current_plan],
            "phase": self.phase.value,
            "iteration_count": self.iteration_count,
            "consecutive_error_count": self.consecutive_error_count,
            "context_statistics": _clone_json_value(self.context_statistics),
        }

    @classmethod
    def from_dict(cls, value: object) -> SessionState:
        mapping = _require_mapping(value, "SessionState")
        _require_exact_keys(
            mapping,
            {
                "session_id",
                "workspace_root",
                "messages",
                "task_summaries",
                "current_plan",
                "phase",
                "iteration_count",
                "consecutive_error_count",
                "context_statistics",
            },
            "SessionState",
        )

        messages = mapping["messages"]
        task_summaries = mapping["task_summaries"]
        current_plan = mapping["current_plan"]
        context_statistics = mapping["context_statistics"]
        if not isinstance(messages, list):
            raise TypeError("SessionState.messages must be a list")
        if not isinstance(task_summaries, list) or any(
            not isinstance(summary, dict) for summary in task_summaries
        ):
            raise TypeError("SessionState.task_summaries must be a list of dictionaries")
        if not isinstance(current_plan, list):
            raise TypeError("SessionState.current_plan must be a list")
        if not isinstance(context_statistics, dict):
            raise TypeError("SessionState.context_statistics must be a dictionary")

        return cls(
            session_id=mapping["session_id"],
            workspace_root=mapping["workspace_root"],
            messages=[Message.from_dict(message) for message in messages],
            task_summaries=task_summaries,
            current_plan=[PlanItem.from_dict(item) for item in current_plan],
            phase=mapping["phase"],
            iteration_count=mapping["iteration_count"],
            consecutive_error_count=mapping["consecutive_error_count"],
            context_statistics=context_statistics,
        )
