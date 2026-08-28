"""Prepare isolated copies of immutable demo-project baselines."""

from __future__ import annotations

import os
import shutil
from os import PathLike
from pathlib import Path

_DEMO_PROJECTS_ROOT = (
    Path(__file__).resolve().parents[1] / "fixtures" / "demo_projects"
)
_IGNORED_GENERATED_NAMES = (
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "*.pyc",
)


def available_demo_projects() -> tuple[str, ...]:
    if not _DEMO_PROJECTS_ROOT.is_dir():
        return ()
    return tuple(
        path.name
        for path in sorted(_DEMO_PROJECTS_ROOT.iterdir())
        if path.is_dir() and (path / "scenario.json").is_file()
    )


def demo_project_path(name: str) -> Path:
    if not isinstance(name, str):
        raise TypeError("demo project name must be a string")
    if name not in available_demo_projects():
        choices = ", ".join(available_demo_projects()) or "none"
        raise ValueError(f"unknown demo project {name!r}; available: {choices}")
    return (_DEMO_PROJECTS_ROOT / name).resolve()


def prepare_demo_project(
    name: str,
    destination: str | PathLike[str],
) -> Path:
    source = demo_project_path(name)
    destination_value = os.fspath(destination)
    if not isinstance(destination_value, str):
        raise TypeError("destination must resolve to a string path")
    target = Path(destination_value).resolve()
    if target.exists():
        raise FileExistsError(f"demo project destination already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        source,
        target,
        ignore=shutil.ignore_patterns(*_IGNORED_GENERATED_NAMES),
    )
    return target
