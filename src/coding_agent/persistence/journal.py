"""Strict append-only JSONL journal for durable session facts."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from enum import StrEnum
from os import PathLike
from pathlib import Path

from coding_agent.interaction.types import InteractionDecision, InteractionRequest
from coding_agent.models.types import (
    JsonValue,
    Message,
    MessageRole,
    PlanItem,
    ToolCall,
    _clone_json_value,
    _coerce_enum,
    _require_exact_keys,
    _require_mapping,
    _require_nonempty_string,
)
from coding_agent.session import ActiveTaskCheckpoint
from coding_agent.tools.base import ToolResult


class PersistenceError(RuntimeError):
    """Base error for session persistence failures."""


class JournalCorruptionError(PersistenceError):
    """Raised when a committed journal record cannot be recovered safely."""


class JournalSequenceError(PersistenceError):
    """Raised when journal sequence numbers are not contiguous."""


class SessionEventKind(StrEnum):
    USER_MESSAGE = "user_message"
    PERMISSION_DECISION = "permission_decision"
    TOOL_CALL_INTENT = "tool_call_intent"
    TOOL_RESULT = "tool_result"
    ASSISTANT_MESSAGE = "assistant_message"
    PLAN_UPDATED = "plan_updated"
    INTERACTION_REQUEST = "interaction_request"
    INTERACTION_DECISION = "interaction_decision"
    CONTEXT_BOUNDARY = "context_boundary"
    TASK_TERMINATED = "task_terminated"
    CONTEXT_CHECKPOINT = "context_checkpoint"


@dataclass(slots=True)
class SessionEvent:
    sequence: int
    kind: SessionEventKind
    data: dict[str, JsonValue]

    def __post_init__(self) -> None:
        if type(self.sequence) is not int:
            raise TypeError("SessionEvent.sequence must be an integer")
        if self.sequence < 1:
            raise ValueError("SessionEvent.sequence must be positive")
        self.kind = _coerce_enum(self.kind, SessionEventKind, "SessionEvent.kind")
        if not isinstance(self.data, dict):
            raise TypeError("SessionEvent.data must be a dictionary")
        self.data = _validate_event_data(self.kind, self.data)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "sequence": self.sequence,
            "kind": self.kind.value,
            "data": _clone_json_value(self.data),
        }

    def to_json_line(self) -> bytes:
        return (
            json.dumps(
                self.to_dict(),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            + b"\n"
        )

    @classmethod
    def from_dict(cls, value: object) -> SessionEvent:
        mapping = _require_mapping(value, "SessionEvent")
        _require_exact_keys(mapping, {"sequence", "kind", "data"}, "SessionEvent")
        data = mapping["data"]
        if not isinstance(data, dict):
            raise TypeError("SessionEvent.data must be a dictionary")
        return cls(sequence=mapping["sequence"], kind=mapping["kind"], data=data)


class SessionJournal:
    def __init__(self, path: str | PathLike[str]) -> None:
        raw = os.fspath(path)
        if not isinstance(raw, str):
            raise TypeError("journal path must resolve to a string")
        if not raw.strip():
            raise ValueError("journal path must not be empty")
        self.path = Path(raw)
        self._lock = threading.Lock()

    @classmethod
    def create(cls, path: str | PathLike[str]) -> SessionJournal:
        journal = cls(path)
        journal.path.parent.mkdir(parents=True, exist_ok=True)
        journal.path.touch(exist_ok=True)
        return journal

    @property
    def next_sequence(self) -> int:
        events = self.read_valid()
        return len(events) + 1

    def append(self, event: SessionEvent) -> SessionEvent:
        if not isinstance(event, SessionEvent):
            raise TypeError("event must be SessionEvent")
        with self._lock:
            if _has_incomplete_tail(self.path):
                raise JournalCorruptionError("journal has an incomplete tail; refusing append")
            events = self._read_valid_unlocked()
            expected = len(events) + 1
            if event.sequence != expected:
                raise JournalSequenceError(f"expected sequence {expected}, got {event.sequence}")
            try:
                with self.path.open("ab") as stream:
                    stream.write(event.to_json_line())
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError as exc:
                raise PersistenceError("failed to append session journal") from exc
        return SessionEvent.from_dict(event.to_dict())

    def read_valid(self) -> list[SessionEvent]:
        with self._lock:
            return self._read_valid_unlocked()

    def _read_valid_unlocked(self) -> list[SessionEvent]:
        try:
            content = self.path.read_bytes()
        except OSError as exc:
            raise PersistenceError("failed to read session journal") from exc
        if not content:
            return []
        lines = content.splitlines(keepends=True)
        events: list[SessionEvent] = []
        for index, line in enumerate(lines, start=1):
            is_last = index == len(lines)
            if is_last and not line.endswith(b"\n"):
                break
            try:
                decoded = line.decode("utf-8")
                value = json.loads(decoded)
                event = SessionEvent.from_dict(value)
            except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
                raise JournalCorruptionError(f"invalid journal record at line {index}") from exc
            expected = len(events) + 1
            if event.sequence != expected:
                raise JournalSequenceError(
                    f"expected sequence {expected}, got {event.sequence} at line {index}"
                )
            events.append(event)
        return events


def _has_incomplete_tail(path: Path) -> bool:
    try:
        size = path.stat().st_size
        if size == 0:
            return False
        with path.open("rb") as stream:
            stream.seek(-1, os.SEEK_END)
            return stream.read(1) != b"\n"
    except OSError as exc:
        raise PersistenceError("failed to inspect session journal") from exc


def _validate_event_data(
    kind: SessionEventKind,
    data: dict[str, JsonValue],
) -> dict[str, JsonValue]:
    label = f"{kind.name} SessionEvent.data"
    mapping = _require_mapping(data, label)
    if kind in {SessionEventKind.USER_MESSAGE, SessionEventKind.ASSISTANT_MESSAGE}:
        _require_exact_keys(mapping, {"message"}, label)
        message = Message.from_dict(mapping["message"])
        expected_role = (
            MessageRole.USER if kind is SessionEventKind.USER_MESSAGE else MessageRole.ASSISTANT
        )
        if message.role is not expected_role:
            raise ValueError(f"{label} message must have role {expected_role.value}")
        return {"message": message.to_dict()}
    if kind in {
        SessionEventKind.PERMISSION_DECISION,
        SessionEventKind.INTERACTION_DECISION,
    }:
        _require_exact_keys(mapping, {"decision"}, label)
        decision = InteractionDecision.from_dict(mapping["decision"])
        return {"decision": decision.to_dict()}
    if kind is SessionEventKind.TOOL_CALL_INTENT:
        _require_exact_keys(mapping, {"call"}, label)
        call = ToolCall.from_dict(mapping["call"])
        return {"call": call.to_dict()}
    if kind is SessionEventKind.TOOL_RESULT:
        _require_exact_keys(mapping, {"result"}, label)
        result = ToolResult.from_dict(mapping["result"])
        return {"result": result.to_dict()}
    if kind is SessionEventKind.PLAN_UPDATED:
        _require_exact_keys(mapping, {"items"}, label)
        items = mapping["items"]
        if not isinstance(items, list):
            raise TypeError(f"{label}.items must be a list")
        return {"items": [PlanItem.from_dict(item).to_dict() for item in items]}
    if kind is SessionEventKind.INTERACTION_REQUEST:
        _require_exact_keys(mapping, {"request"}, label)
        request = InteractionRequest.from_dict(mapping["request"])
        return {"request": request.to_dict()}
    if kind is SessionEventKind.CONTEXT_BOUNDARY:
        _require_exact_keys(mapping, {"reason"}, label)
        return {"reason": _require_nonempty_string(mapping["reason"], f"{label}.reason")}
    if kind is SessionEventKind.CONTEXT_CHECKPOINT:
        _require_exact_keys(mapping, {"checkpoint"}, label)
        checkpoint = ActiveTaskCheckpoint.from_dict(mapping["checkpoint"])
        return {"checkpoint": checkpoint.to_dict()}
    if kind is SessionEventKind.TASK_TERMINATED:
        actual = set(mapping)
        if "reason" not in actual or actual - {"reason", "resumable"}:
            _require_exact_keys(mapping, {"reason", "resumable"}, label)
        reason = _require_nonempty_string(mapping["reason"], f"{label}.reason")
        if "resumable" not in mapping:
            return {"reason": reason}
        resumable = mapping["resumable"]
        if type(resumable) is not bool:
            raise TypeError(f"{label}.resumable must be a boolean")
        return {"reason": reason, "resumable": resumable}
    _require_exact_keys(mapping, {"reason"}, label)
    return {"reason": _require_nonempty_string(mapping["reason"], f"{label}.reason")}
