"""Tool registration, argument validation, and uniform execution."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from coding_agent.cancellation import CancellationToken
from coding_agent.models.base import ToolSchema
from coding_agent.models.types import JsonValue, ToolCall
from coding_agent.permissions.gate import PermissionGate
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
    def __init__(
        self,
        registry: ToolRegistry,
        context: ToolContext,
        *,
        permission_gate: PermissionGate | None = None,
    ) -> None:
        if not isinstance(registry, ToolRegistry):
            raise TypeError("registry must be ToolRegistry")
        if not isinstance(context, ToolContext):
            raise TypeError("context must be ToolContext")
        if permission_gate is not None and not isinstance(permission_gate, PermissionGate):
            raise TypeError("permission_gate must be PermissionGate or None")
        self.registry = registry
        self.context = context
        self.permission_gate = permission_gate

    def schemas(self) -> list[ToolSchema]:
        return self.registry.schemas()

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        if not isinstance(token, CancellationToken):
            raise TypeError("token must be CancellationToken")
        self.context = ToolContext(
            workspace_root=self.context.workspace_root,
            limits=self.context.limits,
            cancellation_token=token,
        )

    def bind_permission_gate(self, permission_gate: PermissionGate) -> None:
        if not isinstance(permission_gate, PermissionGate):
            raise TypeError("permission_gate must be PermissionGate")
        if self.permission_gate is not None and self.permission_gate is not permission_gate:
            raise ValueError("runtime already uses a different permission gate")
        self.permission_gate = permission_gate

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
        if self.permission_gate is not None:
            try:
                self.permission_gate.authorize(call, self.context)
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
                    "tool authorization failed unexpectedly",
                    {},
                )
        try:
            approved_run = getattr(tool, "run_approved", None)
            if self.permission_gate is not None and callable(approved_run):
                outcome = approved_run(call.arguments, self.context)
            else:
                outcome = tool.run(call.arguments, self.context)
        except ToolExecutionError as exc:
            result = self._failure(
                call,
                exc.error_type,
                exc.message,
                exc.details,
            )
        except Exception:
            result = self._failure(
                call,
                "internal_tool_error",
                "tool execution failed unexpectedly",
                {},
            )
        else:
            result = ToolResult(
                call_id=call.id,
                tool_name=call.name,
                success=True,
                data=outcome.data,
                metadata=outcome.metadata,
            )
        if self.permission_gate is not None:
            try:
                self.permission_gate.record_result(call, result)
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
                    "tool result persistence failed unexpectedly",
                    {},
                )
        return result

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
    cancellation_token: CancellationToken | None = None,
    permission_gate: PermissionGate | None = None,
) -> ToolRuntime:
    """Create the deterministic runtime used by the local agent loop."""
    from coding_agent.tools.files import file_tools
    from coding_agent.tools.shell import BashTool

    registry = ToolRegistry()
    for tool in (*file_tools(), BashTool()):
        registry.register(tool)
    return ToolRuntime(
        registry,
        ToolContext.new(
            workspace_root,
            limits=limits,
            cancellation_token=cancellation_token,
        ),
        permission_gate=permission_gate,
    )


def _validate_arguments(
    arguments: dict[str, JsonValue],
    schema: dict[str, JsonValue],
) -> None:
    issues: list[str] = []
    if schema.get("type") != "object":
        raise ArgumentValidationError(["tool schema must have object type"])
    _validate_object(arguments, schema, issues, prefix="")
    if issues:
        raise ArgumentValidationError(issues)


def _validate_object(
    value: dict[str, JsonValue],
    schema: dict[str, JsonValue],
    issues: list[str],
    *,
    prefix: str,
) -> None:
    properties_value = schema.get("properties", {})
    required_value = schema.get("required", [])
    if not isinstance(properties_value, dict) or not isinstance(required_value, list):
        issues.append("tool schema has invalid properties or required")
        return
    properties = cast(dict[str, JsonValue], properties_value)
    required = [item for item in required_value if isinstance(item, str)]

    for name in required:
        if name not in value:
            issues.append(f"missing required argument: {prefix}{name}")
    if schema.get("additionalProperties") is False:
        for name in value:
            if name not in properties:
                issues.append(f"unknown argument: {prefix}{name}")
    for name, item in value.items():
        property_schema = properties.get(name)
        if not isinstance(property_schema, dict):
            continue
        _validate_value(f"{prefix}{name}", item, property_schema, issues)


def _validate_value(
    name: str,
    value: JsonValue,
    schema: dict[str, JsonValue],
    issues: list[str],
) -> None:
    expected_type = schema.get("type")
    if expected_type == "object":
        if not isinstance(value, dict):
            issues.append(f"argument {name} must be object")
            return
        _validate_object(value, schema, issues, prefix=f"{name}.")
        return
    if expected_type == "array":
        if not isinstance(value, list):
            issues.append(f"argument {name} must be array")
            return
        minimum_items = schema.get("minItems")
        if type(minimum_items) is int and len(value) < minimum_items:
            issues.append(f"argument {name} must contain at least {minimum_items} items")
        item_schema = schema.get("items")
        if not isinstance(item_schema, dict):
            issues.append(f"argument {name} has invalid item schema")
            return
        for index, item in enumerate(value):
            _validate_value(f"{name}[{index}]", item, item_schema, issues)
        return
    valid = {
        "string": isinstance(value, str),
        "boolean": type(value) is bool,
        "integer": type(value) is int,
        "number": type(value) in (int, float),
    }.get(expected_type, False)
    if not valid:
        issues.append(f"argument {name} must be {expected_type}")
        return
    allowed = schema.get("enum")
    if isinstance(allowed, list) and value not in allowed:
        issues.append(f"argument {name} must be one of: {', '.join(map(str, allowed))}")
    minimum = schema.get("minimum")
    if minimum is not None and isinstance(value, (int, float)) and value < minimum:
        issues.append(f"argument {name} must be at least {minimum}")
    minimum_length = schema.get("minLength")
    if minimum_length is not None and isinstance(value, str) and len(value) < minimum_length:
        issues.append(f"argument {name} must contain at least {minimum_length} characters")
