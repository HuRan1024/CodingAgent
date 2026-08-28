from collections.abc import Mapping

import pytest

from coding_agent.models.types import JsonValue, ToolCall
from coding_agent.tools.base import (
    ToolContext,
    ToolExecutionError,
    ToolOutcome,
    ToolSpec,
)
from coding_agent.tools.registry import ToolRegistry, ToolRuntime, create_default_runtime


class RecordingTool:
    spec = ToolSpec(
        name="echo",
        description="Echo a value",
        parameters={
            "type": "object",
            "properties": {
                "value": {"type": "string", "minLength": 1},
                "count": {"type": "integer", "minimum": 1},
            },
            "required": ["value"],
            "additionalProperties": False,
        },
    )

    def __init__(self) -> None:
        self.calls: list[dict[str, JsonValue]] = []

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        self.calls.append(dict(arguments))
        return ToolOutcome(
            data={"value": arguments["value"], "workspace": str(context.workspace_root)},
            metadata={"recorded": True},
        )


class RejectedTool(RecordingTool):
    spec = ToolSpec(
        name="rejected",
        description="Always reject",
        parameters={
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    )

    def run(self, arguments, context) -> ToolOutcome:
        raise ToolExecutionError("denied", "operation denied", {"reason": "test"})


class BrokenTool(RejectedTool):
    spec = ToolSpec(
        name="broken",
        description="Always break",
        parameters=RejectedTool.spec.parameters,
    )

    def run(self, arguments, context) -> ToolOutcome:
        raise RuntimeError("sensitive implementation detail")


class NestedRecordingTool(RecordingTool):
    spec = ToolSpec(
        name="nested",
        description="Exercise nested argument validation",
        parameters={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress"],
                            }
                        },
                        "required": ["status"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    )

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        self.calls.append(dict(arguments))
        return ToolOutcome(data={"items": arguments["items"]})


def _runtime(tmp_path, *tools) -> ToolRuntime:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    return ToolRuntime(registry, ToolContext.new(tmp_path))


def test_registry_generates_deterministic_model_schemas(tmp_path) -> None:
    tool = RecordingTool()
    registry = ToolRegistry()
    registry.register(tool)

    assert registry.schemas() == [
        {
            "type": "function",
            "function": {
                "name": "echo",
                "description": "Echo a value",
                "parameters": tool.spec.parameters,
            },
        }
    ]
    assert registry.get("echo") is tool


def test_registry_rejects_duplicate_tool_names() -> None:
    registry = ToolRegistry()
    registry.register(RecordingTool())

    with pytest.raises(ValueError, match="already registered"):
        registry.register(RecordingTool())


def test_default_runtime_registers_project_tools_in_stable_order(tmp_path) -> None:
    runtime = create_default_runtime(tmp_path)

    assert runtime.registry.names() == [
        "list_directory",
        "read_file",
        "search_text",
        "write_file",
        "replace_text",
        "run_command",
    ]


def test_runtime_rejects_unknown_tool_and_lists_available_names(tmp_path) -> None:
    result = _runtime(tmp_path, RecordingTool()).execute(
        ToolCall(id="call-1", name="missing", arguments={})
    )

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "unknown_tool"
    assert result.error.details == {"available_tools": ["echo"]}


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"value": "ok", "extra": True},
        {"value": 1},
        {"value": ""},
        {"value": "ok", "count": 0},
        {"value": "ok", "count": True},
    ],
)
def test_runtime_rejects_invalid_arguments_before_execution(tmp_path, arguments) -> None:
    tool = RecordingTool()

    result = _runtime(tmp_path, tool).execute(
        ToolCall(id="call-1", name="echo", arguments=arguments)
    )

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "invalid_arguments"
    assert tool.calls == []


def test_runtime_wraps_successful_outcome(tmp_path) -> None:
    result = _runtime(tmp_path, RecordingTool()).execute(
        ToolCall(id="call-1", name="echo", arguments={"value": "hello", "count": 2})
    )

    assert result.success is True
    assert result.call_id == "call-1"
    assert result.tool_name == "echo"
    assert result.data == {"value": "hello", "workspace": str(tmp_path.resolve())}
    assert result.metadata == {"recorded": True}


def test_runtime_preserves_expected_tool_error(tmp_path) -> None:
    result = _runtime(tmp_path, RejectedTool()).execute(
        ToolCall(id="call-1", name="rejected", arguments={})
    )

    assert result.success is False
    assert result.error is not None
    assert result.error.to_dict() == {
        "type": "denied",
        "message": "operation denied",
        "details": {"reason": "test"},
    }


def test_runtime_hides_unexpected_exception_details(tmp_path) -> None:
    result = _runtime(tmp_path, BrokenTool()).execute(
        ToolCall(id="call-1", name="broken", arguments={})
    )

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "internal_tool_error"
    assert "sensitive" not in result.error.message
    assert result.error.details == {}


def test_runtime_accepts_valid_nested_array_arguments(tmp_path) -> None:
    tool = NestedRecordingTool()
    arguments = {"items": [{"status": "pending"}]}

    result = _runtime(tmp_path, tool).execute(
        ToolCall(id="call-1", name="nested", arguments=arguments)
    )

    assert result.success is True
    assert tool.calls == [arguments]


@pytest.mark.parametrize(
    "arguments",
    [
        {"items": "not-an-array"},
        {"items": []},
        {"items": [1]},
        {"items": [{}]},
        {"items": [{"status": "completed"}]},
        {"items": [{"status": "pending", "extra": True}]},
    ],
)
def test_runtime_rejects_invalid_nested_array_arguments(tmp_path, arguments) -> None:
    tool = NestedRecordingTool()

    result = _runtime(tmp_path, tool).execute(
        ToolCall(id="call-1", name="nested", arguments=arguments)
    )

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "invalid_arguments"
    assert tool.calls == []
