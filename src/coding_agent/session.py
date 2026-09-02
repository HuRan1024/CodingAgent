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
class ActiveTaskCheckpoint:
    original_request: str
    phase: AgentPhase
    plan: list[PlanItem] = field(default_factory=list)
    plan_signature: str | None = None
    execution_cycle: int = 1
    cycle_iteration: int = 0
    cumulative_iterations: int = 0
    compacted_through_message_index: int = 0
    compaction_count: int = 0
    files_changed: list[str] = field(default_factory=list)
    verification_commands: list[str] = field(default_factory=list)
    verification_results: list[str] = field(default_factory=list)
    recent_errors: list[str] = field(default_factory=list)
    completed_tool_call_ids: list[str] = field(default_factory=list)
    authoritative_facts: list[str] = field(default_factory=list)
    design_decisions: list[str] = field(default_factory=list)
    pending_items: list[str] = field(default_factory=list)
    next_action: str | None = None

    def __post_init__(self) -> None:
        self.original_request = _require_nonempty_string(
            self.original_request, "ActiveTaskCheckpoint.original_request"
        )
        self.phase = _coerce_enum(self.phase, AgentPhase, "ActiveTaskCheckpoint.phase")
        if not isinstance(self.plan, list) or any(
            not isinstance(item, PlanItem) for item in self.plan
        ):
            raise TypeError("ActiveTaskCheckpoint.plan must contain PlanItem values")
        self.plan = [PlanItem.from_dict(item.to_dict()) for item in self.plan]
        self.plan_signature = _optional_nonempty_string(
            self.plan_signature, "ActiveTaskCheckpoint.plan_signature"
        )
        self.execution_cycle = _require_positive_int(
            self.execution_cycle, "ActiveTaskCheckpoint.execution_cycle"
        )
        for name in (
            "cycle_iteration",
            "cumulative_iterations",
            "compacted_through_message_index",
            "compaction_count",
        ):
            setattr(self, name, _require_nonnegative_int(getattr(self, name), name))
        for name in (
            "files_changed",
            "verification_commands",
            "verification_results",
            "recent_errors",
            "completed_tool_call_ids",
            "authoritative_facts",
            "design_decisions",
            "pending_items",
        ):
            setattr(self, name, _require_string_list(getattr(self, name), name))
        self.next_action = _optional_nonempty_string(
            self.next_action, "ActiveTaskCheckpoint.next_action"
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "original_request": self.original_request,
            "phase": self.phase.value,
            "plan": [item.to_dict() for item in self.plan],
            "plan_signature": self.plan_signature,
            "execution_cycle": self.execution_cycle,
            "cycle_iteration": self.cycle_iteration,
            "cumulative_iterations": self.cumulative_iterations,
            "compacted_through_message_index": self.compacted_through_message_index,
            "compaction_count": self.compaction_count,
            "files_changed": list(self.files_changed),
            "verification_commands": list(self.verification_commands),
            "verification_results": list(self.verification_results),
            "recent_errors": list(self.recent_errors),
            "completed_tool_call_ids": list(self.completed_tool_call_ids),
            "authoritative_facts": list(self.authoritative_facts),
            "design_decisions": list(self.design_decisions),
            "pending_items": list(self.pending_items),
            "next_action": self.next_action,
        }

    @classmethod
    def from_dict(cls, value: object) -> ActiveTaskCheckpoint:
        mapping = _require_mapping(value, "ActiveTaskCheckpoint")
        keys = {
            "original_request",
            "phase",
            "plan",
            "plan_signature",
            "execution_cycle",
            "cycle_iteration",
            "cumulative_iterations",
            "compacted_through_message_index",
            "compaction_count",
            "files_changed",
            "verification_commands",
            "verification_results",
            "recent_errors",
            "completed_tool_call_ids",
            "authoritative_facts",
            "design_decisions",
            "pending_items",
            "next_action",
        }
        _require_exact_keys(mapping, keys, "ActiveTaskCheckpoint")
        plan = mapping["plan"]
        if not isinstance(plan, list):
            raise TypeError("ActiveTaskCheckpoint.plan must be a list")
        return cls(
            original_request=mapping["original_request"],
            phase=mapping["phase"],
            plan=[PlanItem.from_dict(item) for item in plan],
            plan_signature=mapping["plan_signature"],
            execution_cycle=mapping["execution_cycle"],
            cycle_iteration=mapping["cycle_iteration"],
            cumulative_iterations=mapping["cumulative_iterations"],
            compacted_through_message_index=mapping["compacted_through_message_index"],
            compaction_count=mapping["compaction_count"],
            files_changed=mapping["files_changed"],
            verification_commands=mapping["verification_commands"],
            verification_results=mapping["verification_results"],
            recent_errors=mapping["recent_errors"],
            completed_tool_call_ids=mapping["completed_tool_call_ids"],
            authoritative_facts=mapping["authoritative_facts"],
            design_decisions=mapping["design_decisions"],
            pending_items=mapping["pending_items"],
            next_action=mapping["next_action"],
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
    active_checkpoint: ActiveTaskCheckpoint | None = None
    execution_cycle: int = 1
    cumulative_iteration_count: int = 0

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
        if self.active_checkpoint is not None and not isinstance(
            self.active_checkpoint, ActiveTaskCheckpoint
        ):
            raise TypeError("SessionState.active_checkpoint must be ActiveTaskCheckpoint or None")
        self.execution_cycle = _require_positive_int(
            self.execution_cycle, "SessionState.execution_cycle"
        )
        self.cumulative_iteration_count = _require_nonnegative_int(
            self.cumulative_iteration_count, "SessionState.cumulative_iteration_count"
        )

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
        self.active_checkpoint = None
        self.execution_cycle = 1
        self.cumulative_iteration_count = 0

    def compact_completed_context(self) -> None:
        """Drop completed-task message detail while retaining durable task summaries."""
        if self.active_task_start_index is not None:
            raise ValueError("cannot compact completed context while a task is active")
        self.messages.clear()
        self.current_plan.clear()
        self.phase = AgentPhase.INITIALIZING
        self.iteration_count = 0
        self.consecutive_error_count = 0
        self.context_statistics.clear()
        self.active_checkpoint = None
        self.execution_cycle = 1
        self.cumulative_iteration_count = 0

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
            "active_checkpoint": (
                None if self.active_checkpoint is None else self.active_checkpoint.to_dict()
            ),
            "execution_cycle": self.execution_cycle,
            "cumulative_iteration_count": self.cumulative_iteration_count,
        }

    @classmethod
    def from_dict(cls, value: object) -> SessionState:
        mapping = _require_mapping(value, "SessionState")
        normalized = dict(mapping)
        normalized.setdefault("active_checkpoint", None)
        normalized.setdefault("execution_cycle", 1)
        normalized.setdefault("cumulative_iteration_count", 0)
        _require_exact_keys(
            normalized,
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
                "active_checkpoint",
                "execution_cycle",
                "cumulative_iteration_count",
            },
            "SessionState",
        )

        messages = normalized["messages"]
        task_summaries = normalized["task_summaries"]
        current_plan = normalized["current_plan"]
        context_statistics = normalized["context_statistics"]
        if not isinstance(messages, list):
            raise TypeError("SessionState.messages must be a list")
        if not isinstance(task_summaries, list):
            raise TypeError("SessionState.task_summaries must be a list")
        if not isinstance(current_plan, list):
            raise TypeError("SessionState.current_plan must be a list")
        if not isinstance(context_statistics, dict):
            raise TypeError("SessionState.context_statistics must be a dictionary")

        return cls(
            session_id=normalized["session_id"],
            workspace_root=normalized["workspace_root"],
            messages=[Message.from_dict(message) for message in messages],
            task_summaries=[TaskSummary.from_dict(summary) for summary in task_summaries],
            current_plan=[PlanItem.from_dict(item) for item in current_plan],
            phase=normalized["phase"],
            iteration_count=normalized["iteration_count"],
            consecutive_error_count=normalized["consecutive_error_count"],
            context_statistics=context_statistics,
            active_task_start_index=normalized["active_task_start_index"],
            active_checkpoint=(
                None
                if normalized["active_checkpoint"] is None
                else ActiveTaskCheckpoint.from_dict(normalized["active_checkpoint"])
            ),
            execution_cycle=normalized["execution_cycle"],
            cumulative_iteration_count=normalized["cumulative_iteration_count"],
        )


def _require_positive_int(value: object, name: str) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


def _optional_nonempty_string(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _require_nonempty_string(value, name)
