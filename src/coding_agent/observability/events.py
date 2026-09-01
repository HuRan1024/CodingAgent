"""Structured runtime events with recursive credential redaction."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol, TextIO, runtime_checkable

from coding_agent.models.types import (
    JsonValue,
    _clone_json_value,
    _ensure_json_value,
    _require_nonempty_string,
)

_REDACTED = "[REDACTED]"
_CREDENTIAL_KEYS = {
    "authorization",
    "apikey",
    "accesstoken",
    "refreshtoken",
    "password",
    "secret",
    "clientsecret",
}


class EventKind(StrEnum):
    TASK_STARTED = "task_started"
    CONTEXT_BUILT = "context_built"
    CONTEXT_COMPACTION_STARTED = "context_compaction_started"
    CONTEXT_COMPACTED = "context_compacted"
    EXECUTION_CYCLE_STARTED = "execution_cycle_started"
    SAFETY_RECOVERY_STARTED = "safety_recovery_started"
    STATE_TRANSITION = "state_transition"
    MODEL_CALL_STARTED = "model_call_started"
    MODEL_STREAM_EVENT = "model_stream_event"
    MODEL_CALL_COMPLETED = "model_call_completed"
    MODEL_CALL_FAILED = "model_call_failed"
    MODEL_RETRY = "model_retry"
    TOOL_CALL_STARTED = "tool_call_started"
    TOOL_CALL_COMPLETED = "tool_call_completed"
    PLAN_UPDATED = "plan_updated"
    TASK_TERMINATED = "task_terminated"


@dataclass(frozen=True, slots=True)
class AgentEvent:
    kind: EventKind
    timestamp: str
    session_id: str | None
    data: dict[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        try:
            kind = self.kind if isinstance(self.kind, EventKind) else EventKind(self.kind)
        except (TypeError, ValueError) as exc:
            raise ValueError("AgentEvent.kind must be a valid EventKind") from exc
        timestamp = _require_nonempty_string(self.timestamp, "AgentEvent.timestamp")
        session_id = self.session_id
        if session_id is not None:
            session_id = _require_nonempty_string(session_id, "AgentEvent.session_id")
        if not isinstance(self.data, dict):
            raise TypeError("AgentEvent.data must be a dictionary")
        _ensure_json_value(self.data, "AgentEvent.data")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "timestamp", timestamp)
        object.__setattr__(self, "session_id", session_id)
        object.__setattr__(self, "data", _clone_json_value(self.data))

    @classmethod
    def now(
        cls,
        kind: EventKind,
        *,
        session_id: str | None,
        data: dict[str, JsonValue] | None = None,
    ) -> AgentEvent:
        return cls(
            kind=kind,
            timestamp=datetime.now(UTC).isoformat(),
            session_id=session_id,
            data=data or {},
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind.value,
            "timestamp": self.timestamp,
            "session_id": self.session_id,
            "data": _clone_json_value(self.data),
        }


@runtime_checkable
class EventSink(Protocol):
    def emit(self, event: AgentEvent) -> None:
        """Accept one structured event."""


class NullEventSink:
    def emit(self, event: AgentEvent) -> None:
        if not isinstance(event, AgentEvent):
            raise TypeError("event must be AgentEvent")


class RecordingEventSink:
    def __init__(self, *, sensitive_values: Iterable[str] = ()) -> None:
        self._sensitive_values = _normalize_sensitive_values(sensitive_values)
        self.events: list[dict[str, JsonValue]] = []

    def emit(self, event: AgentEvent) -> None:
        self.events.append(_sanitize_event(event, self._sensitive_values))


class ConsoleEventSink:
    def __init__(
        self,
        stream: TextIO,
        *,
        sensitive_values: Iterable[str] = (),
    ) -> None:
        if not callable(getattr(stream, "write", None)):
            raise TypeError("stream must provide write()")
        self._stream = stream
        self._sensitive_values = _normalize_sensitive_values(sensitive_values)

    def emit(self, event: AgentEvent) -> None:
        sanitized = _sanitize_event(event, self._sensitive_values)
        data = json.dumps(
            sanitized["data"],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        self._stream.write(f"[{event.kind.value}] {data}\n")


def emit_safely(sink: EventSink, event: AgentEvent) -> None:
    try:
        sink.emit(event)
    except Exception:
        return


def _normalize_sensitive_values(values: Iterable[str]) -> tuple[str, ...]:
    if isinstance(values, str):
        raise TypeError("sensitive_values must be an iterable of strings")
    normalized: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise TypeError("sensitive_values must contain only strings")
        if not value:
            raise ValueError("sensitive_values must not contain empty strings")
        normalized.append(value)
    return tuple(normalized)


def _sanitize_event(
    event: AgentEvent,
    sensitive_values: tuple[str, ...],
) -> dict[str, JsonValue]:
    if not isinstance(event, AgentEvent):
        raise TypeError("event must be AgentEvent")
    return {
        "kind": event.kind.value,
        "timestamp": event.timestamp,
        "session_id": event.session_id,
        "data": _redact_value(event.data, sensitive_values),
    }


def _redact_value(value: JsonValue, sensitive_values: tuple[str, ...]) -> JsonValue:
    if isinstance(value, dict):
        sanitized: dict[str, JsonValue] = {}
        for key, item in value.items():
            normalized_key = "".join(character for character in key.lower() if character.isalnum())
            sanitized[key] = (
                _REDACTED
                if normalized_key in _CREDENTIAL_KEYS
                else _redact_value(item, sensitive_values)
            )
        return sanitized
    if isinstance(value, list):
        return [_redact_value(item, sensitive_values) for item in value]
    if isinstance(value, str):
        for secret in sensitive_values:
            value = value.replace(secret, _REDACTED)
    return value
