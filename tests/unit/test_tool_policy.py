from __future__ import annotations

import os
from pathlib import Path

import pytest

from coding_agent.tools.base import ToolExecutionError
from coding_agent.tools.policy import WorkspacePolicy


def test_workspace_root_must_exist_and_be_a_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="exist"):
        WorkspacePolicy(tmp_path / "missing")

    file_path = tmp_path / "file.txt"
    file_path.write_text("content", encoding="utf-8")
    with pytest.raises(ValueError, match="directory"):
        WorkspacePolicy(file_path)


@pytest.mark.parametrize(
    "path",
    ["/etc/passwd", "../outside", "nested/../outside", r"C:\\temp\\x", r"\\server\\share"],
)
def test_workspace_policy_rejects_non_posix_or_escaping_paths(
    tmp_path: Path,
    path: str,
) -> None:
    policy = WorkspacePolicy(tmp_path)

    with pytest.raises(ToolExecutionError) as caught:
        policy.resolve(path)

    assert caught.value.error_type == "workspace_violation"


def test_workspace_policy_accepts_dot_and_nested_relative_paths(tmp_path: Path) -> None:
    policy = WorkspacePolicy(tmp_path)

    assert policy.resolve(".") == tmp_path.resolve()
    assert policy.resolve("nested/file.txt") == tmp_path.resolve() / "nested/file.txt"


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlinks unavailable")
def test_workspace_policy_rejects_symlink_escape(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    try:
        (workspace / "escape").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"cannot create symlink: {exc}")

    policy = WorkspacePolicy(workspace)
    with pytest.raises(ToolExecutionError) as caught:
        policy.resolve("escape/new.txt")

    assert caught.value.error_type == "workspace_violation"
