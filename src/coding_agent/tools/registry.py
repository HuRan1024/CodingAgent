"""Tool registration, argument validation, and uniform execution."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from coding_agent.models.base import ToolSchema
from coding_agent.models.types import JsonValue, ToolCall
from coding_agent.tools.base import (
    Tool,
    ToolContext,
    ToolError,
    ToolExecutionError,
    ToolLimits,
    ToolResult,
)


class ArgumentValidationError(ValueError):
    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("; ".join(issues))


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        name = tool.spec.name
        if name in self._tools:
            raise ValueError(f"tool {name!r} is already registered")
        self._tools[name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools)

    def schemas(self) -> list[ToolSchema]:
        return [tool.spec.to_api_schema() for tool in self._tools.values()]


class ToolRuntime:
    def __init__(self, registry: ToolRegistry, context: ToolContext) -> None:
        self.registry = registry
        self.context = context

    def schemas(self) -> list[ToolSchema]:
        return self.registry.schemas()

    def execute(self, call: ToolCall) -> ToolResult:
        tool = self.registry.get(call.name)
        if tool is None:
            return self._failure(
                call,
                "unknown_tool",
                f"unknown tool: {call.name}",
                {"available_tools": self.registry.names()},
            )
        try:
            _validate_arguments(call.arguments, tool.spec.parameters)
        except ArgumentValidationError as exc:
            return self._failure(
                call,
                "invalid_arguments",
                "tool arguments failed validation",
                {"issues": exc.issues},
            )
        try:
            outcome = tool.run(call.arguments, self.context)
        except ToolExecutionError as exc:
            return self._failure(
                call,
                exc.error_type,
                exc.message,
                exc.details,
            )
        except Exception:
            return self._failure(
                call,
                "internal_tool_error",
                "tool execution failed unexpectedly",
                {},
            )
        return ToolResult(
            call_id=call.id,
            tool_name=call.name,
            success=True,
            data=outcome.data,
            metadata=outcome.metadata,
        )

    @staticmethod
    def _failure(
        call: ToolCall,
        error_type: str,
        message: str,
        details: dict[str, JsonValue],
    ) -> ToolResult:
        return ToolResult(
            call_id=call.id,
            tool_name=call.name,
            success=False,
            error=ToolError(type=error_type, message=message, details=details),
        )


def create_default_runtime(
    workspace_root: str | Path,
    *,
    limits: ToolLimits | None = None,
) -> ToolRuntime:
    """Create the deterministic runtime used by the local agent loop."""
    from coding_agent.tools.files import file_tools
    from coding_agent.tools.shell import BashTool

    registry = ToolRegistry()
    for tool in (*file_tools(), BashTool()):
        registry.register(tool)
    return ToolRuntime(
        registry,
        ToolContext.new(workspace_root, limits=limits),
    )


def _validate_arguments(
    arguments: dict[str, JsonValue],
    schema: dict[str, JsonValue],
) -> None:
    issues: list[str] = []
    if schema.get("type") != "object":
        raise ArgumentValidationError(["tool schema must have object type"])
    properties_value = schema.get("properties", {})
    required_value = schema.get("required", [])
    if not isinstance(properties_value, dict) or not isinstance(required_value, list):
        raise ArgumentValidationError(["tool schema has invalid properties or required"])
    properties = cast(dict[str, JsonValue], properties_value)
    required = [item for item in required_value if isinstance(item, str)]

    for name in required:
        if name not in arguments:
            issues.append(f"missing required argument: {name}")
    if schema.get("additionalProperties") is False:
        for name in arguments:
            if name not in properties:
                issues.append(f"unknown argument: {name}")
    for name, value in arguments.items():
        property_schema = properties.get(name)
        if not isinstance(property_schema, dict):
            continue
        _validate_value(name, value, property_schema, issues)
    if issues:
        raise ArgumentValidationError(issues)


def _validate_value(
    name: str,
    value: JsonValue,
    schema: dict[str, JsonValue],
    issues: list[str],
) -> None:
    expected_type = schema.get("type")
    valid = {
        "string": isinstance(value, str),
        "boolean": type(value) is bool,
        "integer": type(value) is int,
        "number": type(value) in (int, float),
    }.get(expected_type, False)
    if not valid:
        issues.append(f"argument {name} must be {expected_type}")
        return
    minimum = schema.get("minimum")
    if minimum is not None and isinstance(value, (int, float)) and value < minimum:
        issues.append(f"argument {name} must be at least {minimum}")
    minimum_length = schema.get("minLength")
    if minimum_length is not None and isinstance(value, str) and len(value) < minimum_length:
        issues.append(f"argument {name} must contain at least {minimum_length} characters")
