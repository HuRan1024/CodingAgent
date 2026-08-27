"""Workspace path validation shared by local tools."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from coding_agent.tools.base import ToolExecutionError

_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")


class WorkspacePolicy:
    """Resolve POSIX-style relative paths without leaving one workspace."""

    def __init__(self, workspace_root: str | Path) -> None:
        root = Path(workspace_root)
        if not root.exists():
            raise ValueError("workspace root must exist")
        if not root.is_dir():
            raise ValueError("workspace root must be a directory")
        self.root = root.resolve(strict=True)

    def resolve(self, path: str, *, must_exist: bool = False) -> Path:
        if not isinstance(path, str):
            raise TypeError("workspace path must be a string")
        if not path or "\x00" in path or "\\" in path:
            self._reject(path, "path must be a non-empty POSIX relative path")
        if _WINDOWS_DRIVE.match(path):
            self._reject(path, "Windows absolute paths are not allowed")

        posix_path = PurePosixPath(path)
        if posix_path.is_absolute() or ".." in posix_path.parts:
            self._reject(path, "path must remain relative to the workspace")

        try:
            candidate = (self.root / Path(*posix_path.parts)).resolve(
                strict=must_exist
            )
        except FileNotFoundError as exc:
            raise ToolExecutionError(
                "file_not_found",
                f"workspace path does not exist: {path}",
                {"path": path},
            ) from exc
        if candidate != self.root and self.root not in candidate.parents:
            self._reject(path, "resolved path escapes the workspace")
        return candidate

    @staticmethod
    def _reject(path: str, reason: str) -> None:
        raise ToolExecutionError(
            "workspace_violation",
            reason,
            {"path": path},
        )
