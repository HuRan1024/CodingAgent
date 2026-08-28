import json
import subprocess
import sys
from pathlib import Path

import pytest
from tests.support.demo_projects import (
    available_demo_projects,
    demo_project_path,
    prepare_demo_project,
)


def _file_snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_demo_project_catalog_contains_only_approved_happy_path() -> None:
    assert available_demo_projects() == ("happy_path",)

    project = demo_project_path("happy_path")
    assert {
        path.relative_to(project).as_posix()
        for path in project.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix != ".pyc"
    } == {
        "README.md",
        "SCENARIO.md",
        "pyproject.toml",
        "scenario.json",
        "scenario_tests.py",
        "src/demo_app.py",
    }
    scenario = json.loads((project / "scenario.json").read_text(encoding="utf-8"))
    assert scenario == {
        "id": "happy_path",
        "title": "用户名规范化",
        "task_prompt": (
            "修复用户名规范化功能。先阅读 README.md 和 scenario_tests.py，"
            "不要修改测试，并运行项目测试验证结果。"
        ),
        "test_command": "python -m pytest scenario_tests.py -q",
        "expected_initial_exit_code": 1,
        "expected_initial_failures": 3,
        "mutable_paths": ["src/demo_app.py"],
        "protected_paths": [
            "README.md",
            "SCENARIO.md",
            "pyproject.toml",
            "scenario.json",
            "scenario_tests.py",
        ],
    }


def test_prepared_project_is_an_isolated_copy_and_refuses_overwrite(tmp_path) -> None:
    source = demo_project_path("happy_path")
    original = _file_snapshot(source)
    destination = tmp_path / "happy-path-run"

    prepared = prepare_demo_project("happy_path", destination)
    (prepared / "src" / "demo_app.py").write_text(
        "def normalize_username(value: str) -> str:\n    return 'changed'\n",
        encoding="utf-8",
    )

    assert prepared == destination.resolve()
    assert _file_snapshot(source) == original
    with pytest.raises(FileExistsError, match="already exists"):
        prepare_demo_project("happy_path", destination)


def test_prepare_demo_project_rejects_unknown_name_without_creating_target(
    tmp_path,
) -> None:
    destination = tmp_path / "unknown-run"

    with pytest.raises(ValueError, match="unknown demo project"):
        prepare_demo_project("missing", destination)

    assert destination.exists() is False


def test_happy_path_copy_has_three_stable_initial_failures(tmp_path) -> None:
    project = prepare_demo_project("happy_path", tmp_path / "baseline-run")

    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "scenario_tests.py", "-q"],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert completed.returncode == 1
    assert "3 failed" in completed.stdout
