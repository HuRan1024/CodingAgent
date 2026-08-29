"""Provider-independent domain types used by the agent core."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeAlias, TypeVar

JsonValue: TypeAlias = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]

_EnumT = TypeVar("_EnumT", bound=StrEnum)


def _require_mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping")
    if any(not isinstance(key, str) for key in value):
        raise TypeError(f"{name} keys must be strings")
    return value


def _require_exact_keys(value: Mapping[str, object], expected: set[str], name: str) -> None:
    actual = set(value)
    missing = sorted(expected - actual)
    unknown = sorted(actual - expected)
    if missing or unknown:
        parts = []
        if missing:
            parts.append(f"missing keys: {', '.join(missing)}")
        if unknown:
            parts.append(f"unknown keys: {', '.join(unknown)}")
        raise TypeError(f"{name} has invalid fields ({'; '.join(parts)})")


def _require_nonempty_string(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value.strip():
        raise ValueError(f"{name} must not be empty")
    return value


def _coerce_enum(value: object, enum_type: type[_EnumT], name: str) -> _EnumT:
    if isinstance(value, enum_type):
        return value
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string or {enum_type.__name__}")
    try:
        return enum_type(value)
    except ValueError as exc:
        choices = ", ".join(item.value for item in enum_type)
        raise ValueError(f"{name} must be one of: {choices}") from exc


def _require_nonnegative_int(value: object, name: str) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    return value


def _ensure_json_value(value: object, name: str = "value") -> JsonValue:
    if value is None or isinstance(value, (bool, str)):
        return value
    if type(value) is int:
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise TypeError(f"{name} must contain finite JSON numbers")
        return value
    if isinstance(value, list):
        for index, item in enumerate(value):
            _ensure_json_value(item, f"{name}[{index}]")
        return value
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{name} must contain only string JSON object keys")
            _ensure_json_value(item, f"{name}.{key}")
        return value
    raise TypeError(f"{name} must be a JSON-compatible value")


def _clone_json_value(value: JsonValue) -> JsonValue:
    if isinstance(value, list):
        return [_clone_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _clone_json_value(item) for key, item in value.items()}
    return value


class MessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class PlanStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    BLOCKED = "blocked"


class AgentPhase(StrEnum):
    INITIALIZING = "initializing"
    PLANNING = "planning"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    WAITING_FOR_USER = "waiting_for_user"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, JsonValue]

    def __post_init__(self) -> None:
        self.id = _require_nonempty_string(self.id, "ToolCall.id")
        self.name = _require_nonempty_string(self.name, "ToolCall.name")
        if not isinstance(self.arguments, dict):
            raise TypeError("ToolCall.arguments must be a dictionary")
        _ensure_json_value(self.arguments, "ToolCall.arguments")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "id": self.id,
            "name": self.name,
            "arguments": _clone_json_value(self.arguments),
        }

    @classmethod
    def from_dict(cls, value: object) -> ToolCall:
        mapping = _require_mapping(value, "ToolCall")
        _require_exact_keys(mapping, {"id", "name", "arguments"}, "ToolCall")
        arguments = mapping["arguments"]
        if not isinstance(arguments, dict):
            raise TypeError("ToolCall.arguments must be a dictionary")
        return cls(id=mapping["id"], name=mapping["name"], arguments=arguments)


@dataclass(slots=True)
class Message:
    role: MessageRole
    content: str | None
    reasoning_content: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.role = _coerce_enum(self.role, MessageRole, "Message.role")
        if self.content is not None and not isinstance(self.content, str):
            raise TypeError("Message.content must be a string or None")
        if self.reasoning_content is not None:
            self.reasoning_content = _require_nonempty_string(
                self.reasoning_content, "Message.reasoning_content"
            )
        if not isinstance(self.tool_calls, list) or any(
            not isinstance(call, ToolCall) for call in self.tool_calls
        ):
            raise TypeError("Message.tool_calls must be a list of ToolCall values")

        if self.role is MessageRole.ASSISTANT:
            if self.content is None and not self.tool_calls:
                raise ValueError("assistant Message requires content or tool_calls")
            if self.tool_call_id is not None:
                raise ValueError("assistant Message cannot have tool_call_id")
            return

        if self.content is None:
            raise ValueError(f"{self.role.value} Message requires content")
        if self.reasoning_content is not None:
            raise ValueError(f"{self.role.value} Message cannot have reasoning_content")
        if self.tool_calls:
            raise ValueError(f"{self.role.value} Message cannot have tool_calls")

        if self.role is MessageRole.TOOL:
            if self.tool_call_id is None:
                raise ValueError("tool Message requires tool_call_id")
            self.tool_call_id = _require_nonempty_string(
                self.tool_call_id, "tool Message.tool_call_id"
            )
        elif self.tool_call_id is not None:
            raise ValueError(f"{self.role.value} Message cannot have tool_call_id")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "role": self.role.value,
            "content": self.content,
            "reasoning_content": self.reasoning_content,
            "tool_call_id": self.tool_call_id,
            "tool_calls": [call.to_dict() for call in self.tool_calls],
        }

    @classmethod
    def from_dict(cls, value: object) -> Message:
        mapping = _require_mapping(value, "Message")
        _require_exact_keys(
            mapping,
            {"role", "content", "reasoning_content", "tool_call_id", "tool_calls"},
            "Message",
        )
        tool_calls = mapping["tool_calls"]
        if not isinstance(tool_calls, list):
            raise TypeError("Message.tool_calls must be a list")
        return cls(
            role=mapping["role"],
            content=mapping["content"],
            reasoning_content=mapping["reasoning_content"],
            tool_call_id=mapping["tool_call_id"],
            tool_calls=[ToolCall.from_dict(call) for call in tool_calls],
        )


@dataclass(slots=True)
class UsageInfo:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def __post_init__(self) -> None:
        self.prompt_tokens = _require_nonnegative_int(self.prompt_tokens, "UsageInfo.prompt_tokens")
        self.completion_tokens = _require_nonnegative_int(
            self.completion_tokens, "UsageInfo.completion_tokens"
        )
        self.total_tokens = _require_nonnegative_int(self.total_tokens, "UsageInfo.total_tokens")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }

    @classmethod
    def from_dict(cls, value: object) -> UsageInfo:
        mapping = _require_mapping(value, "UsageInfo")
        _require_exact_keys(
            mapping,
            {"prompt_tokens", "completion_tokens", "total_tokens"},
            "UsageInfo",
        )
        return cls(
            prompt_tokens=mapping["prompt_tokens"],
            completion_tokens=mapping["completion_tokens"],
            total_tokens=mapping["total_tokens"],
        )


@dataclass(slots=True)
class ModelResponse:
    message: Message
    finish_reason: str | None
    usage: UsageInfo = field(default_factory=UsageInfo)

    def __post_init__(self) -> None:
        if not isinstance(self.message, Message):
            raise TypeError("ModelResponse.message must be a Message")
        if self.message.role is not MessageRole.ASSISTANT:
            raise ValueError("ModelResponse.message must have the assistant role")
        if self.finish_reason is not None and not isinstance(self.finish_reason, str):
            raise TypeError("ModelResponse.finish_reason must be a string or None")
        if not isinstance(self.usage, UsageInfo):
            raise TypeError("ModelResponse.usage must be UsageInfo")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "message": self.message.to_dict(),
            "finish_reason": self.finish_reason,
            "usage": self.usage.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: object) -> ModelResponse:
        mapping = _require_mapping(value, "ModelResponse")
        _require_exact_keys(
            mapping,
            {"message", "finish_reason", "usage"},
            "ModelResponse",
        )
        return cls(
            message=Message.from_dict(mapping["message"]),
            finish_reason=mapping["finish_reason"],
            usage=UsageInfo.from_dict(mapping["usage"]),
        )


@dataclass(slots=True)
class PlanItem:
    id: str
    description: str
    status: PlanStatus
    verification: str

    def __post_init__(self) -> None:
        self.id = _require_nonempty_string(self.id, "PlanItem.id")
        self.description = _require_nonempty_string(self.description, "PlanItem.description")
        self.status = _coerce_enum(self.status, PlanStatus, "PlanItem.status")
        self.verification = _require_nonempty_string(self.verification, "PlanItem.verification")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "id": self.id,
            "description": self.description,
            "status": self.status.value,
            "verification": self.verification,
        }

    @classmethod
    def from_dict(cls, value: object) -> PlanItem:
        mapping = _require_mapping(value, "PlanItem")
        _require_exact_keys(
            mapping,
            {"id", "description", "status", "verification"},
            "PlanItem",
        )
        return cls(
            id=mapping["id"],
            description=mapping["description"],
            status=mapping["status"],
            verification=mapping["verification"],
        )
