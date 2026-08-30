from __future__ import annotations

from pathlib import Path

from coding_agent.cancellation import CancellationToken
from coding_agent.models.types import ToolCall
from coding_agent.tools.base import ToolContext, ToolLimits
from coding_agent.tools.files import (
    ListDirectoryTool,
    ReadFileTool,
    ReplaceTextTool,
    SearchTextTool,
    WriteFileTool,
)
from coding_agent.tools.registry import ToolRegistry, ToolRuntime


def make_runtime(
    tmp_path: Path,
    tool: object,
    *,
    cancellation_token: CancellationToken | None = None,
    **limit_overrides: int,
) -> ToolRuntime:
    limits = ToolLimits(**limit_overrides)
    registry = ToolRegistry()
    registry.register(tool)  # type: ignore[arg-type]
    return ToolRuntime(
        registry,
        ToolContext.new(
            tmp_path,
            limits=limits,
            cancellation_token=cancellation_token,
        ),
    )


def execute(runtime: ToolRuntime, name: str, arguments: dict[str, object]):
    return runtime.execute(ToolCall(id="call-1", name=name, arguments=arguments))


def test_list_directory_is_shallow_sorted_and_truncated(tmp_path: Path) -> None:
    (tmp_path / "z.txt").write_text("z", encoding="utf-8")
    (tmp_path / "a-dir").mkdir()
    (tmp_path / "a-dir" / "nested.txt").write_text("nested", encoding="utf-8")
    runtime = make_runtime(tmp_path, ListDirectoryTool(), max_directory_entries=1)

    result = execute(runtime, "list_directory", {"path": "."})

    assert result.success is True
    assert result.data == {"entries": [{"name": "a-dir", "type": "directory"}]}
    assert result.metadata == {"truncated": True, "original_entries": 2}


def test_read_file_preserves_head_and_tail_when_truncated(tmp_path: Path) -> None:
    (tmp_path / "long.txt").write_text("0123456789abcdef", encoding="utf-8")
    runtime = make_runtime(tmp_path, ReadFileTool(), max_file_read_chars=10)

    result = execute(runtime, "read_file", {"path": "long.txt"})

    assert result.success is True
    assert result.data["content"].startswith("01234")  # type: ignore[index]
    assert result.data["content"].endswith("bcdef")  # type: ignore[index]
    assert "truncated" in result.data["content"]  # type: ignore[index]
    assert result.metadata == {"truncated": True, "original_chars": 16}


def test_search_text_is_literal_case_sensitive_and_reports_skips(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("Needle [x]\nneedle\nNeedle", encoding="utf-8")
    (tmp_path / "binary.bin").write_bytes(b"\xff\xfe")
    (tmp_path / "large.txt").write_text("Needle " * 20, encoding="utf-8")
    runtime = make_runtime(
        tmp_path,
        SearchTextTool(),
        max_search_matches=1,
        max_search_file_bytes=30,
    )

    result = execute(runtime, "search_text", {"query": "Needle", "path": "."})

    assert result.success is True
    assert result.data == {
        "matches": [{"path": "a.txt", "line": 1, "column": 1, "text": "Needle [x]"}]
    }
    assert result.metadata == {
        "truncated": True,
        "skipped_large_files": 1,
        "skipped_non_utf8_files": 1,
    }


def test_write_file_creates_parents_and_requires_explicit_overwrite(tmp_path: Path) -> None:
    runtime = make_runtime(tmp_path, WriteFileTool())

    created = execute(
        runtime,
        "write_file",
        {"path": "nested/new.txt", "content": "first"},
    )
    refused = execute(
        runtime,
        "write_file",
        {"path": "nested/new.txt", "content": "second"},
    )
    overwritten = execute(
        runtime,
        "write_file",
        {"path": "nested/new.txt", "content": "second", "overwrite": True},
    )

    assert created.success is True
    assert refused.success is False
    assert refused.error is not None and refused.error.type == "file_exists"
    assert overwritten.success is True
    assert (tmp_path / "nested/new.txt").read_text(encoding="utf-8") == "second"


def test_cancelled_file_write_finishes_atomic_replace_before_reporting_cancel(
    tmp_path: Path,
) -> None:
    token = CancellationToken()
    token.cancel()
    runtime = make_runtime(
        tmp_path,
        WriteFileTool(),
        cancellation_token=token,
    )

    result = execute(
        runtime,
        "write_file",
        {"path": "complete.txt", "content": "complete contents"},
    )

    assert result.success is False
    assert result.error is not None
    assert result.error.type == "cancelled"
    assert (tmp_path / "complete.txt").read_text(encoding="utf-8") == "complete contents"


def test_replace_text_is_atomic_and_requires_exact_match_count(tmp_path: Path) -> None:
    target = tmp_path / "sample.txt"
    target.write_text("one two one", encoding="utf-8")
    runtime = make_runtime(tmp_path, ReplaceTextTool())

    too_many = execute(
        runtime,
        "replace_text",
        {"path": "sample.txt", "old_text": "one", "new_text": "1"},
    )
    assert too_many.success is False
    assert target.read_text(encoding="utf-8") == "one two one"

    missing = execute(
        runtime,
        "replace_text",
        {"path": "sample.txt", "old_text": "missing", "new_text": "x"},
    )
    assert missing.success is False
    assert target.read_text(encoding="utf-8") == "one two one"

    replaced = execute(
        runtime,
        "replace_text",
        {
            "path": "sample.txt",
            "old_text": "one",
            "new_text": "1",
            "expected_replacements": 2,
        },
    )
    assert replaced.success is True
    assert replaced.data == {"replacements": 2}
    assert target.read_text(encoding="utf-8") == "1 two 1"


def test_file_tool_rejects_escape_without_side_effect(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    runtime = make_runtime(workspace, WriteFileTool())

    result = execute(
        runtime,
        "write_file",
        {"path": "../outside.txt", "content": "unsafe"},
    )

    assert result.success is False
    assert result.error is not None and result.error.type == "workspace_violation"
    assert not (tmp_path / "outside.txt").exists()
