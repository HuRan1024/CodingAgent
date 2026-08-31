"""Provider-independent model streaming event contracts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum

from coding_agent.models.base import ModelProviderError
from coding_agent.models.types import (
    JsonValue,
    Message,
    MessageRole,
    ModelResponse,
    ToolCall,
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


def _require_nonempty_delta(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if value == "":
        raise ValueError(f"{name} must not be empty")
    return value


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
            self.delta = _require_nonempty_delta(self.delta, "ModelStreamEvent.delta")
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
            self.delta = _require_nonempty_delta(self.delta, "ModelStreamEvent.delta")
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


@dataclass(slots=True)
class _ToolCallDraft:
    call_id: str
    name: str
    argument_parts: list[str]


class ModelStreamAssembler:
    """Strictly assemble complete provider events into one model response."""

    def __init__(self) -> None:
        self._text_parts: list[str] = []
        self._reasoning_parts: list[str] = []
        self._tool_drafts: dict[int, _ToolCallDraft] = {}
        self._usage: UsageInfo | None = None
        self._finish_reason: str | None = None
        self._cancelled = False

    def accept(self, event: ModelStreamEvent) -> None:
        if not isinstance(event, ModelStreamEvent):
            self._invalid()
        if self._cancelled:
            self._cancelled_error()
        if self._finish_reason is not None:
            if event.kind is ModelStreamEventKind.USAGE and self._usage is None:
                self._usage = UsageInfo.from_dict(event.usage.to_dict())
                return
            self._invalid()

        if event.kind is ModelStreamEventKind.TEXT_DELTA:
            self._text_parts.append(event.delta)
            return
        if event.kind is ModelStreamEventKind.REASONING_DELTA:
            self._reasoning_parts.append(event.delta)
            return
        if event.kind is ModelStreamEventKind.TOOL_CALL_START:
            if event.index in self._tool_drafts:
                self._invalid()
            self._tool_drafts[event.index] = _ToolCallDraft(
                call_id=event.call_id,
                name=event.name,
                argument_parts=[],
            )
            return
        if event.kind is ModelStreamEventKind.TOOL_CALL_DELTA:
            draft = self._tool_drafts.get(event.index)
            if draft is None:
                self._invalid()
            draft.argument_parts.append(event.delta)
            return
        if event.kind is ModelStreamEventKind.USAGE:
            if self._usage is not None:
                self._invalid()
            self._usage = UsageInfo.from_dict(event.usage.to_dict())
            return
        self._finish_reason = event.finish_reason

    def cancel(self) -> None:
        self._cancelled = True

    def finish(self) -> ModelResponse:
        if self._cancelled:
            self._cancelled_error()
        if self._finish_reason is None:
            raise ModelProviderError("incomplete_stream", retryable=True)
        try:
            tool_calls = self._finish_tool_calls()
            content = "".join(self._text_parts) or None
            reasoning = "".join(self._reasoning_parts) or None
            return ModelResponse(
                message=Message(
                    role=MessageRole.ASSISTANT,
                    content=content,
                    reasoning_content=reasoning,
                    tool_calls=tool_calls,
                ),
                finish_reason=self._finish_reason,
                usage=(
                    UsageInfo()
                    if self._usage is None
                    else UsageInfo.from_dict(self._usage.to_dict())
                ),
            )
        except ModelProviderError:
            raise
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            raise ModelProviderError("invalid_response", retryable=False) from exc

    def _finish_tool_calls(self) -> list[ToolCall]:
        indices = sorted(self._tool_drafts)
        if indices != list(range(len(indices))):
            self._invalid()
        calls: list[ToolCall] = []
        for index in indices:
            draft = self._tool_drafts[index]
            if not draft.argument_parts:
                self._invalid()
            arguments = json.loads("".join(draft.argument_parts))
            if not isinstance(arguments, dict):
                self._invalid()
            calls.append(
                ToolCall(
                    id=draft.call_id,
                    name=draft.name,
                    arguments=arguments,
                )
            )
        return calls

    @staticmethod
    def _invalid() -> None:
        raise ModelProviderError("invalid_response", retryable=False)

    @staticmethod
    def _cancelled_error() -> None:
        raise ModelProviderError("cancelled", retryable=False)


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
