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


def _require_string_list(value: object, name: str) -> list[str]:
    if not isinstance(value, list):
        raise TypeError(f"{name} must be a list")
    if any(not isinstance(item, str) for item in value):
        raise TypeError(f"{name} must contain only strings")
    return list(value)


@dataclass(slots=True)
class TaskSummary:
    user_request: str
    result: str
    files_changed: list[str] = field(default_factory=list)
    verification_commands: list[str] = field(default_factory=list)
    verification_results: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.user_request = _require_nonempty_string(self.user_request, "TaskSummary.user_request")
        self.result = _require_nonempty_string(self.result, "TaskSummary.result")
        self.files_changed = _require_string_list(self.files_changed, "TaskSummary.files_changed")
        self.verification_commands = _require_string_list(
            self.verification_commands, "TaskSummary.verification_commands"
        )
        self.verification_results = _require_string_list(
            self.verification_results, "TaskSummary.verification_results"
        )
        self.limitations = _require_string_list(self.limitations, "TaskSummary.limitations")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "user_request": self.user_request,
            "result": self.result,
            "files_changed": list(self.files_changed),
            "verification_commands": list(self.verification_commands),
            "verification_results": list(self.verification_results),
            "limitations": list(self.limitations),
        }

    @classmethod
    def from_dict(cls, value: object) -> TaskSummary:
        mapping = _require_mapping(value, "TaskSummary")
        _require_exact_keys(
            mapping,
            {
                "user_request",
                "result",
                "files_changed",
                "verification_commands",
                "verification_results",
                "limitations",
            },
            "TaskSummary",
        )
        return cls(
            user_request=mapping["user_request"],
            result=mapping["result"],
            files_changed=mapping["files_changed"],
            verification_commands=mapping["verification_commands"],
            verification_results=mapping["verification_results"],
            limitations=mapping["limitations"],
        )


@dataclass(slots=True)
class SessionState:
    session_id: str
    workspace_root: str
    messages: list[Message] = field(default_factory=list)
    task_summaries: list[TaskSummary] = field(default_factory=list)
    current_plan: list[PlanItem] = field(default_factory=list)
    phase: AgentPhase = AgentPhase.INITIALIZING
    iteration_count: int = 0
    consecutive_error_count: int = 0
    context_statistics: dict[str, JsonValue] = field(default_factory=dict)
    active_task_start_index: int | None = None

    def __post_init__(self) -> None:
        self.session_id = _require_nonempty_string(self.session_id, "SessionState.session_id")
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
            not isinstance(summary, TaskSummary) for summary in self.task_summaries
        ):
            raise TypeError("SessionState.task_summaries must be a list of TaskSummary values")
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
        _ensure_json_value(self.context_statistics, "SessionState.context_statistics")
        if self.active_task_start_index is not None:
            if type(self.active_task_start_index) is not int:
                raise TypeError("SessionState.active_task_start_index must be an integer or None")
            if not 0 <= self.active_task_start_index <= len(self.messages):
                raise ValueError("SessionState.active_task_start_index must refer to messages")

    @classmethod
    def new(
        cls,
        workspace_root: str | PathLike[str],
        *,
        session_id: str | None = None,
        phase: AgentPhase | str = AgentPhase.INITIALIZING,
    ) -> SessionState:
        path = os.fspath(workspace_root)
        if not isinstance(path, str):
            raise TypeError("workspace_root must resolve to a string path")
        return cls(
            session_id=str(uuid4()) if session_id is None else session_id,
            workspace_root=path,
            phase=phase,
        )

    def clear_context(self) -> None:
        """Reset active context while preserving session identity and workspace."""

        self.messages.clear()
        self.task_summaries.clear()
        self.current_plan.clear()
        self.phase = AgentPhase.INITIALIZING
        self.iteration_count = 0
        self.consecutive_error_count = 0
        self.context_statistics.clear()
        self.active_task_start_index = None

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "session_id": self.session_id,
            "workspace_root": self.workspace_root,
            "messages": [message.to_dict() for message in self.messages],
            "task_summaries": [summary.to_dict() for summary in self.task_summaries],
            "current_plan": [item.to_dict() for item in self.current_plan],
            "phase": self.phase.value,
            "iteration_count": self.iteration_count,
            "consecutive_error_count": self.consecutive_error_count,
            "context_statistics": _clone_json_value(self.context_statistics),
            "active_task_start_index": self.active_task_start_index,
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
                "active_task_start_index",
            },
            "SessionState",
        )

        messages = mapping["messages"]
        task_summaries = mapping["task_summaries"]
        current_plan = mapping["current_plan"]
        context_statistics = mapping["context_statistics"]
        if not isinstance(messages, list):
            raise TypeError("SessionState.messages must be a list")
        if not isinstance(task_summaries, list):
            raise TypeError("SessionState.task_summaries must be a list")
        if not isinstance(current_plan, list):
            raise TypeError("SessionState.current_plan must be a list")
        if not isinstance(context_statistics, dict):
            raise TypeError("SessionState.context_statistics must be a dictionary")

        return cls(
            session_id=mapping["session_id"],
            workspace_root=mapping["workspace_root"],
            messages=[Message.from_dict(message) for message in messages],
            task_summaries=[TaskSummary.from_dict(summary) for summary in task_summaries],
            current_plan=[PlanItem.from_dict(item) for item in current_plan],
            phase=mapping["phase"],
            iteration_count=mapping["iteration_count"],
            consecutive_error_count=mapping["consecutive_error_count"],
            context_statistics=context_statistics,
            active_task_start_index=mapping["active_task_start_index"],
        )
