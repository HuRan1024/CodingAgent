"""Linux-first state directory and stable project path helpers."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from os import PathLike
from pathlib import Path


def canonical_workspace_root(workspace_root: str | PathLike[str]) -> Path:
    value = os.fspath(workspace_root)
    if not isinstance(value, str):
        raise TypeError("workspace_root must resolve to a string path")
    if not value.strip():
        raise ValueError("workspace_root must not be empty")
    return Path(value).expanduser().resolve()


def project_id_for(workspace_root: str | PathLike[str]) -> str:
    canonical = canonical_workspace_root(workspace_root)
    return hashlib.sha256(os.fsencode(canonical)).hexdigest()


def resolve_state_root(
    explicit: str | PathLike[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    home: str | PathLike[str] | None = None,
) -> Path:
    if explicit is not None:
        return _absolute_path(explicit, "state_root")

    environment = os.environ if environ is None else environ
    xdg_value = environment.get("XDG_STATE_HOME", "")
    if xdg_value:
        xdg_root = Path(xdg_value).expanduser()
        if not xdg_root.is_absolute():
            raise ValueError("XDG_STATE_HOME must be an absolute path")
        return xdg_root.resolve() / "coding-agent"

    home_root = Path.home() if home is None else _absolute_path(home, "home")
    return (home_root / ".local" / "state" / "coding-agent").resolve()


def _absolute_path(value: str | PathLike[str], name: str) -> Path:
    raw = os.fspath(value)
    if not isinstance(raw, str):
        raise TypeError(f"{name} must resolve to a string path")
    if not raw.strip():
        raise ValueError(f"{name} must not be empty")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()
