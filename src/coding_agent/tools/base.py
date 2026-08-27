"""Shared result types for local tool execution."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from coding_agent.models.types import (
    JsonValue,
    _clone_json_value,
    _ensure_json_value,
    _require_exact_keys,
    _require_mapping,
    _require_nonempty_string,
)


@dataclass(slots=True)
class ToolError:
    type: str
    message: str
    details: dict[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.type = _require_nonempty_string(self.type, "ToolError.type")
        self.message = _require_nonempty_string(self.message, "ToolError.message")
        if not isinstance(self.details, dict):
            raise TypeError("ToolError.details must be a dictionary")
        _ensure_json_value(self.details, "ToolError.details")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "type": self.type,
            "message": self.message,
            "details": _clone_json_value(self.details),
        }

    @classmethod
    def from_dict(cls, value: object) -> ToolError:
        mapping = _require_mapping(value, "ToolError")
        _require_exact_keys(mapping, {"type", "message", "details"}, "ToolError")
        details = mapping["details"]
        if not isinstance(details, dict):
            raise TypeError("ToolError.details must be a dictionary")
        return cls(
            type=mapping["type"],
            message=mapping["message"],
            details=details,
        )


@dataclass(slots=True)
class ToolResult:
    call_id: str
    tool_name: str
    success: bool
    data: JsonValue = None
    error: ToolError | None = None
    metadata: dict[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.call_id = _require_nonempty_string(self.call_id, "ToolResult.call_id")
        self.tool_name = _require_nonempty_string(self.tool_name, "ToolResult.tool_name")
        if type(self.success) is not bool:
            raise TypeError("ToolResult.success must be a boolean")
        _ensure_json_value(self.data, "ToolResult.data")
        if self.error is not None and not isinstance(self.error, ToolError):
            raise TypeError("ToolResult.error must be ToolError or None")
        if self.success and self.error is not None:
            raise ValueError("successful ToolResult must not include error")
        if not self.success and self.error is None:
            raise ValueError("failed ToolResult must include error")
        if not isinstance(self.metadata, dict):
            raise TypeError("ToolResult.metadata must be a dictionary")
        _ensure_json_value(self.metadata, "ToolResult.metadata")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "call_id": self.call_id,
            "tool_name": self.tool_name,
            "success": self.success,
            "data": _clone_json_value(self.data),
            "error": None if self.error is None else self.error.to_dict(),
            "metadata": _clone_json_value(self.metadata),
        }

    @classmethod
    def from_dict(cls, value: object) -> ToolResult:
        mapping = _require_mapping(value, "ToolResult")
        _require_exact_keys(
            mapping,
            {"call_id", "tool_name", "success", "data", "error", "metadata"},
            "ToolResult",
        )
        error_value = mapping["error"]
        if error_value is not None and not isinstance(error_value, Mapping):
            raise TypeError("ToolResult.error must be a mapping or None")
        metadata = mapping["metadata"]
        if not isinstance(metadata, dict):
            raise TypeError("ToolResult.metadata must be a dictionary")
        return cls(
            call_id=mapping["call_id"],
            tool_name=mapping["tool_name"],
            success=mapping["success"],
            data=mapping["data"],
            error=None if error_value is None else ToolError.from_dict(error_value),
            metadata=metadata,
        )
