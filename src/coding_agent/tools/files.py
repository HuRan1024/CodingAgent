"""Workspace-scoped file tools."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from pathlib import Path

from coding_agent.models.types import JsonValue
from coding_agent.tools.base import (
    ToolContext,
    ToolExecutionError,
    ToolOutcome,
    ToolSpec,
)
from coding_agent.tools.policy import WorkspacePolicy


def _object_schema(
    properties: dict[str, JsonValue],
    required: list[str],
) -> dict[str, JsonValue]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _path_schema(default: str | None = None) -> dict[str, JsonValue]:
    schema: dict[str, JsonValue] = {"type": "string", "minLength": 1}
    if default is not None:
        schema["default"] = default
    return schema


def _require_file(path: Path, display_path: str) -> None:
    if not path.exists():
        raise ToolExecutionError(
            "file_not_found", "file does not exist", {"path": display_path}
        )
    if not path.is_file():
        raise ToolExecutionError(
            "not_a_file", "path is not a file", {"path": display_path}
        )


def _read_utf8(path: Path, display_path: str) -> str:
    _require_file(path, display_path)
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ToolExecutionError(
            "invalid_encoding",
            "file is not valid UTF-8",
            {"path": display_path},
        ) from exc
    except OSError as exc:
        raise ToolExecutionError(
            "file_error", "could not read file", {"path": display_path}
        ) from exc


def _truncate_head_tail(value: str, maximum: int) -> tuple[str, bool]:
    if len(value) <= maximum:
        return value, False
    head_length = maximum // 2
    tail_length = maximum - head_length
    marker = "\n... [truncated] ...\n"
    return value[:head_length] + marker + value[-tail_length:], True


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
            temporary_name = temporary.name
        os.replace(temporary_name, path)
    except OSError as exc:
        raise ToolExecutionError(
            "file_error", "could not write file", {"path": str(path)}
        ) from exc
    finally:
        if temporary_name is not None:
            try:
                Path(temporary_name).unlink(missing_ok=True)
            except OSError:
                pass


class ListDirectoryTool:
    spec = ToolSpec(
        name="list_directory",
        description="List one level of a workspace directory in sorted order.",
        parameters=_object_schema(
            {"path": _path_schema(".")},
            [],
        ),
    )

    def run(
        self, arguments: Mapping[str, JsonValue], context: ToolContext
    ) -> ToolOutcome:
        display_path = str(arguments.get("path", "."))
        path = WorkspacePolicy(context.workspace_root).resolve(
            display_path, must_exist=True
        )
        if not path.is_dir():
            raise ToolExecutionError(
                "not_a_directory", "path is not a directory", {"path": display_path}
            )
        entries = sorted(path.iterdir(), key=lambda item: item.name)
        maximum = context.limits.max_directory_entries
        data = [
            {
                "name": entry.name,
                "type": (
                    "directory"
                    if entry.is_dir()
                    else "file"
                    if entry.is_file()
                    else "other"
                ),
            }
            for entry in entries[:maximum]
        ]
        return ToolOutcome(
            data={"entries": data},
            metadata={
                "truncated": len(entries) > maximum,
                "original_entries": len(entries),
            },
        )


class ReadFileTool:
    spec = ToolSpec(
        name="read_file",
        description="Read one UTF-8 workspace file with bounded output.",
        parameters=_object_schema({"path": _path_schema()}, ["path"]),
    )

    def run(
        self, arguments: Mapping[str, JsonValue], context: ToolContext
    ) -> ToolOutcome:
        display_path = str(arguments["path"])
        path = WorkspacePolicy(context.workspace_root).resolve(
            display_path, must_exist=True
        )
        content = _read_utf8(path, display_path)
        bounded, truncated = _truncate_head_tail(
            content, context.limits.max_file_read_chars
        )
        return ToolOutcome(
            data={"content": bounded},
            metadata={"truncated": truncated, "original_chars": len(content)},
        )


class SearchTextTool:
    spec = ToolSpec(
        name="search_text",
        description="Search recursively for a case-sensitive literal string.",
        parameters=_object_schema(
            {"query": _path_schema(), "path": _path_schema(".")},
            ["query"],
        ),
    )

    def run(
        self, arguments: Mapping[str, JsonValue], context: ToolContext
    ) -> ToolOutcome:
        query = str(arguments["query"])
        display_path = str(arguments.get("path", "."))
        policy = WorkspacePolicy(context.workspace_root)
        root = policy.resolve(display_path, must_exist=True)
        if not root.is_dir():
            raise ToolExecutionError(
                "not_a_directory", "search path is not a directory", {"path": display_path}
            )

        matches: list[dict[str, JsonValue]] = []
        skipped_large = 0
        skipped_non_utf8 = 0
        truncated = False
        for candidate in sorted(root.rglob("*")):
            if not candidate.is_file():
                continue
            relative = candidate.relative_to(context.workspace_root).as_posix()
            try:
                safe_candidate = policy.resolve(relative, must_exist=True)
            except ToolExecutionError:
                continue
            if safe_candidate.stat().st_size > context.limits.max_search_file_bytes:
                skipped_large += 1
                continue
            try:
                content = safe_candidate.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                skipped_non_utf8 += 1
                continue
            except OSError:
                continue
            for line_number, line in enumerate(content.splitlines(), start=1):
                start = 0
                while True:
                    column = line.find(query, start)
                    if column < 0:
                        break
                    if len(matches) >= context.limits.max_search_matches:
                        truncated = True
                        break
                    matches.append(
                        {
                            "path": relative,
                            "line": line_number,
                            "column": column + 1,
                            "text": line,
                        }
                    )
                    start = column + len(query)
        return ToolOutcome(
            data={"matches": matches},
            metadata={
                "truncated": truncated,
                "skipped_large_files": skipped_large,
                "skipped_non_utf8_files": skipped_non_utf8,
            },
        )


class WriteFileTool:
    spec = ToolSpec(
        name="write_file",
        description="Create or explicitly overwrite a UTF-8 workspace file.",
        parameters=_object_schema(
            {
                "path": _path_schema(),
                "content": {"type": "string"},
                "overwrite": {"type": "boolean", "default": False},
            },
            ["path", "content"],
        ),
    )

    def run(
        self, arguments: Mapping[str, JsonValue], context: ToolContext
    ) -> ToolOutcome:
        display_path = str(arguments["path"])
        path = WorkspacePolicy(context.workspace_root).resolve(display_path)
        if path.exists() and not bool(arguments.get("overwrite", False)):
            raise ToolExecutionError(
                "file_exists",
                "file already exists; set overwrite=true to replace it",
                {"path": display_path},
            )
        if path.exists() and not path.is_file():
            raise ToolExecutionError(
                "not_a_file", "path is not a file", {"path": display_path}
            )
        content = str(arguments["content"])
        _atomic_write(path, content)
        return ToolOutcome(
            data={"path": display_path, "characters_written": len(content)}
        )


class ReplaceTextTool:
    spec = ToolSpec(
        name="replace_text",
        description="Atomically replace an exact number of literal occurrences.",
        parameters=_object_schema(
            {
                "path": _path_schema(),
                "old_text": _path_schema(),
                "new_text": {"type": "string"},
                "expected_replacements": {
                    "type": "integer",
                    "minimum": 1,
                    "default": 1,
                },
            },
            ["path", "old_text", "new_text"],
        ),
    )

    def run(
        self, arguments: Mapping[str, JsonValue], context: ToolContext
    ) -> ToolOutcome:
        display_path = str(arguments["path"])
        path = WorkspacePolicy(context.workspace_root).resolve(
            display_path, must_exist=True
        )
        content = _read_utf8(path, display_path)
        old_text = str(arguments["old_text"])
        expected = int(arguments.get("expected_replacements", 1))
        actual = content.count(old_text)
        if actual != expected:
            raise ToolExecutionError(
                "replacement_count_mismatch",
                "replacement count did not match expectation; file was not changed",
                {"expected": expected, "actual": actual, "path": display_path},
            )
        new_content = content.replace(old_text, str(arguments["new_text"]))
        _atomic_write(path, new_content)
        return ToolOutcome(data={"replacements": actual})


def file_tools() -> tuple[
    ListDirectoryTool,
    ReadFileTool,
    SearchTextTool,
    WriteFileTool,
    ReplaceTextTool,
]:
    return (
        ListDirectoryTool(),
        ReadFileTool(),
        SearchTextTool(),
        WriteFileTool(),
        ReplaceTextTool(),
    )
