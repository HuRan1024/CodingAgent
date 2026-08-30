"""Shared result types for local tool execution."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from coding_agent.cancellation import CancellationToken
from coding_agent.models.types import (
    JsonValue,
    _clone_json_value,
    _ensure_json_value,
    _require_exact_keys,
    _require_mapping,
    _require_nonempty_string,
)


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, JsonValue]

    def __post_init__(self) -> None:
        _require_nonempty_string(self.name, "ToolSpec.name")
        _require_nonempty_string(self.description, "ToolSpec.description")
        if not isinstance(self.parameters, dict):
            raise TypeError("ToolSpec.parameters must be a dictionary")
        _ensure_json_value(self.parameters, "ToolSpec.parameters")

    def to_api_schema(self) -> dict[str, JsonValue]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": _clone_json_value(self.parameters),
            },
        }


@dataclass(frozen=True, slots=True)
class ToolLimits:
    command_timeout_seconds: float = 30.0
    max_command_output_chars: int = 20_000
    max_file_read_chars: int = 100_000
    max_directory_entries: int = 500
    max_search_matches: int = 200
    max_search_file_bytes: int = 1_000_000

    def __post_init__(self) -> None:
        if type(self.command_timeout_seconds) not in (int, float):
            raise TypeError("command_timeout_seconds must be numeric")
        if not math.isfinite(self.command_timeout_seconds) or self.command_timeout_seconds <= 0:
            raise ValueError("command_timeout_seconds must be finite and positive")
        for name in (
            "max_command_output_chars",
            "max_file_read_chars",
            "max_directory_entries",
            "max_search_matches",
            "max_search_file_bytes",
        ):
            value = getattr(self, name)
            if type(value) is not int:
                raise TypeError(f"{name} must be an integer")
            if value <= 0:
                raise ValueError(f"{name} must be positive")


@dataclass(frozen=True, slots=True)
class ToolContext:
    workspace_root: Path
    limits: ToolLimits = field(default_factory=ToolLimits)
    cancellation_token: CancellationToken | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.workspace_root, Path):
            raise TypeError("workspace_root must be a Path")
        try:
            root = self.workspace_root.resolve(strict=True)
        except FileNotFoundError as exc:
            raise ValueError("workspace_root must exist") from exc
        if not root.is_dir():
            raise ValueError("workspace_root must be a directory")
        if not isinstance(self.limits, ToolLimits):
            raise TypeError("limits must be ToolLimits")
        if self.cancellation_token is not None and not isinstance(
            self.cancellation_token, CancellationToken
        ):
            raise TypeError("cancellation_token must be CancellationToken or None")
        object.__setattr__(self, "workspace_root", root)

    @classmethod
    def new(
        cls,
        workspace_root: str | Path,
        *,
        limits: ToolLimits | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> ToolContext:
        return cls(
            workspace_root=Path(workspace_root),
            limits=limits or ToolLimits(),
            cancellation_token=cancellation_token,
        )


@dataclass(slots=True)
class ToolOutcome:
    data: JsonValue = None
    metadata: dict[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _ensure_json_value(self.data, "ToolOutcome.data")
        if not isinstance(self.metadata, dict):
            raise TypeError("ToolOutcome.metadata must be a dictionary")
        _ensure_json_value(self.metadata, "ToolOutcome.metadata")


class ToolExecutionError(Exception):
    def __init__(
        self,
        error_type: str,
        message: str,
        details: dict[str, JsonValue] | None = None,
    ) -> None:
        self.error_type = _require_nonempty_string(error_type, "ToolExecutionError.error_type")
        self.message = _require_nonempty_string(message, "ToolExecutionError.message")
        if details is not None and not isinstance(details, dict):
            raise TypeError("ToolExecutionError.details must be a dictionary")
        self.details = details or {}
        _ensure_json_value(self.details, "ToolExecutionError.details")
        super().__init__(message)


class Tool(Protocol):
    spec: ToolSpec

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome: ...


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
