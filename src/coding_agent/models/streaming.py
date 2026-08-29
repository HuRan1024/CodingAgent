"""Provider-independent model streaming event contracts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from coding_agent.models.types import (
    JsonValue,
    UsageInfo,
    _coerce_enum,
    _require_exact_keys,
    _require_mapping,
    _require_nonempty_string,
    _require_nonnegative_int,
)


class ModelStreamEventKind(StrEnum):
    TEXT_DELTA = "text_delta"
    REASONING_DELTA = "reasoning_delta"
    TOOL_CALL_START = "tool_call_start"
    TOOL_CALL_DELTA = "tool_call_delta"
    USAGE = "usage"
    FINISH = "finish"


@dataclass(slots=True)
class ModelStreamEvent:
    """A closed, JSON-serializable variant in the model stream protocol."""

    kind: ModelStreamEventKind
    delta: str | None = None
    index: int | None = None
    call_id: str | None = None
    name: str | None = None
    usage: UsageInfo | None = None
    finish_reason: str | None = None

    def __post_init__(self) -> None:
        self.kind = _coerce_enum(self.kind, ModelStreamEventKind, "ModelStreamEvent.kind")
        if self.kind in {
            ModelStreamEventKind.TEXT_DELTA,
            ModelStreamEventKind.REASONING_DELTA,
        }:
            self.delta = _require_nonempty_string(self.delta, "ModelStreamEvent.delta")
            self._reject_present("index", "call_id", "name", "usage", "finish_reason")
            return

        if self.kind is ModelStreamEventKind.TOOL_CALL_START:
            self.index = _require_nonnegative_int(self.index, "ModelStreamEvent.index")
            self.call_id = _require_nonempty_string(self.call_id, "ModelStreamEvent.call_id")
            self.name = _require_nonempty_string(self.name, "ModelStreamEvent.name")
            self._reject_present("delta", "usage", "finish_reason")
            return

        if self.kind is ModelStreamEventKind.TOOL_CALL_DELTA:
            self.index = _require_nonnegative_int(self.index, "ModelStreamEvent.index")
            self.delta = _require_nonempty_string(self.delta, "ModelStreamEvent.delta")
            self._reject_present("call_id", "name", "usage", "finish_reason")
            return

        if self.kind is ModelStreamEventKind.USAGE:
            if not isinstance(self.usage, UsageInfo):
                raise TypeError("ModelStreamEvent.usage must be UsageInfo")
            self._reject_present("delta", "index", "call_id", "name", "finish_reason")
            return

        self.finish_reason = _require_nonempty_string(
            self.finish_reason, "ModelStreamEvent.finish_reason"
        )
        self._reject_present("delta", "index", "call_id", "name", "usage")

    def _reject_present(self, *field_names: str) -> None:
        present = [name for name in field_names if getattr(self, name) is not None]
        if present:
            fields = ", ".join(present)
            raise ValueError(f"{self.kind.value} ModelStreamEvent cannot have fields: {fields}")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind.value,
            "delta": self.delta,
            "index": self.index,
            "call_id": self.call_id,
            "name": self.name,
            "usage": None if self.usage is None else self.usage.to_dict(),
            "finish_reason": self.finish_reason,
        }

    @classmethod
    def from_dict(cls, value: object) -> ModelStreamEvent:
        mapping = _require_mapping(value, "ModelStreamEvent")
        _require_exact_keys(
            mapping,
            {"kind", "delta", "index", "call_id", "name", "usage", "finish_reason"},
            "ModelStreamEvent",
        )
        usage_value = mapping["usage"]
        return cls(
            kind=mapping["kind"],
            delta=mapping["delta"],
            index=mapping["index"],
            call_id=mapping["call_id"],
            name=mapping["name"],
            usage=None if usage_value is None else UsageInfo.from_dict(usage_value),
            finish_reason=mapping["finish_reason"],
        )


def text_delta(delta: str) -> ModelStreamEvent:
    return ModelStreamEvent(kind=ModelStreamEventKind.TEXT_DELTA, delta=delta)


def reasoning_delta(delta: str) -> ModelStreamEvent:
    return ModelStreamEvent(kind=ModelStreamEventKind.REASONING_DELTA, delta=delta)


def tool_start(*, index: int, call_id: str, name: str) -> ModelStreamEvent:
    return ModelStreamEvent(
        kind=ModelStreamEventKind.TOOL_CALL_START,
        index=index,
        call_id=call_id,
        name=name,
    )


def tool_delta(*, index: int, arguments_delta: str) -> ModelStreamEvent:
    return ModelStreamEvent(
        kind=ModelStreamEventKind.TOOL_CALL_DELTA,
        index=index,
        delta=arguments_delta,
    )


def usage_event(usage: UsageInfo) -> ModelStreamEvent:
    return ModelStreamEvent(kind=ModelStreamEventKind.USAGE, usage=usage)


def finish_event(finish_reason: str) -> ModelStreamEvent:
    return ModelStreamEvent(
        kind=ModelStreamEventKind.FINISH,
        finish_reason=finish_reason,
    )
