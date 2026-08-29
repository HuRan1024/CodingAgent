import json
from pathlib import Path

from coding_agent.models.types import ToolCall
from coding_agent.permissions.preview import ToolPreviewer
from coding_agent.tools.base import ToolContext


def _context(tmp_path: Path) -> ToolContext:
    return ToolContext.new(tmp_path)


def test_file_preview_defaults_to_decision_relevant_fields(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("old", encoding="utf-8")
    call = ToolCall(
        id="write-1",
        name="write_file",
        arguments={"path": "notes.txt", "content": "new", "overwrite": True},
    )

    preview = ToolPreviewer().preview(call, _context(tmp_path))

    assert preview.to_dict() == {
        "summary": "Overwrite workspace file",
        "target": "notes.txt",
        "reason": None,
    }
    rendered = preview.render()
    assert "notes.txt" in rendered
    assert "digest" not in rendered.lower()
    assert "hash" not in rendered.lower()
    assert "digest" not in json.dumps(preview.to_dict())


def test_command_preview_shows_the_complete_command(tmp_path: Path) -> None:
    command = "python -m pytest tests/unit/test_example.py -q"
    call = ToolCall(id="run-1", name="run_command", arguments={"command": command})

    preview = ToolPreviewer().preview(call, _context(tmp_path))

    assert preview.to_dict() == {
        "summary": "Run Bash command",
        "target": command,
        "reason": None,
    }


def test_file_preview_becomes_stale_when_original_file_changes(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("old", encoding="utf-8")
    call = ToolCall(
        id="replace-1",
        name="replace_text",
        arguments={
            "path": "notes.txt",
            "old_text": "old",
            "new_text": "new",
        },
    )
    preview = ToolPreviewer().preview(call, _context(tmp_path))

    assert preview.is_current(call, _context(tmp_path)) is True
    target.write_text("changed outside approval", encoding="utf-8")

    assert preview.is_current(call, _context(tmp_path)) is False


def test_file_preview_becomes_stale_when_approved_arguments_change(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("old", encoding="utf-8")
    approved = ToolCall(
        id="write-1",
        name="write_file",
        arguments={"path": "notes.txt", "content": "first", "overwrite": True},
    )
    changed = ToolCall(
        id="write-1",
        name="write_file",
        arguments={"path": "notes.txt", "content": "second", "overwrite": True},
    )
    preview = ToolPreviewer().preview(approved, _context(tmp_path))

    assert preview.is_current(changed, _context(tmp_path)) is False


def test_new_file_preview_becomes_stale_if_target_appears(tmp_path: Path) -> None:
    call = ToolCall(
        id="write-1",
        name="write_file",
        arguments={"path": "new.txt", "content": "new"},
    )
    preview = ToolPreviewer().preview(call, _context(tmp_path))

    assert preview.is_current(call, _context(tmp_path)) is True
    (tmp_path / "new.txt").write_text("created elsewhere", encoding="utf-8")

    assert preview.is_current(call, _context(tmp_path)) is False
