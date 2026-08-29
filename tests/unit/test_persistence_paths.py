from pathlib import Path

import pytest

from coding_agent.persistence.paths import (
    canonical_workspace_root,
    project_id_for,
    resolve_state_root,
)


def test_explicit_state_root_overrides_xdg_and_home(tmp_path: Path) -> None:
    explicit = tmp_path / "explicit"

    resolved = resolve_state_root(
        explicit,
        environ={"XDG_STATE_HOME": str(tmp_path / "xdg")},
        home=tmp_path / "home",
    )

    assert resolved == explicit.resolve()


def test_state_root_uses_absolute_xdg_directory(tmp_path: Path) -> None:
    xdg = tmp_path / "xdg-state"

    resolved = resolve_state_root(environ={"XDG_STATE_HOME": str(xdg)})

    assert resolved == xdg.resolve() / "coding-agent"


def test_state_root_falls_back_to_linux_user_state_directory(tmp_path: Path) -> None:
    resolved = resolve_state_root(environ={}, home=tmp_path / "home")

    assert resolved == (tmp_path / "home" / ".local" / "state" / "coding-agent").resolve()


def test_state_root_rejects_relative_xdg_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="XDG_STATE_HOME"):
        resolve_state_root(environ={"XDG_STATE_HOME": "relative/state"}, home=tmp_path)


def test_project_id_is_stable_for_equivalent_workspace_paths(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()

    assert project_id_for(workspace) == project_id_for(workspace / ".")
    assert canonical_workspace_root(workspace / ".") == workspace.resolve()


def test_project_id_differs_for_different_workspace_paths(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    assert project_id_for(first) != project_id_for(second)


@pytest.mark.parametrize("value", ["", "   ", 1, True])
def test_workspace_path_rejects_invalid_values(value: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        canonical_workspace_root(value)  # type: ignore[arg-type]
