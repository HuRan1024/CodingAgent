from pathlib import Path

import pytest

import coding_agent.config as config_module
from coding_agent.config import AgentConfig, ConfigurationError


def _clear_config_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "DEEPSEEK_MODEL",
        "DEEPSEEK_THINKING",
        "CODING_AGENT_MAX_ITERATIONS",
        "CODING_AGENT_COMMAND_TIMEOUT",
        "CODING_AGENT_CONTEXT_WINDOW_TOKENS",
        "CODING_AGENT_MAX_OUTPUT_TOKENS",
        "CODING_AGENT_CONTEXT_EFFECTIVE_RATIO",
        "CODING_AGENT_COMPACTION_TRIGGER_RATIO",
        "CODING_AGENT_COMPACTION_TARGET_RATIO",
        "CODING_AGENT_TASK_TIMEOUT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_config_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_config_environment(monkeypatch)

    with pytest.raises(ConfigurationError, match="DEEPSEEK_API_KEY"):
        AgentConfig.from_env()


def test_config_uses_documented_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only-key")

    config = AgentConfig.from_env()

    assert config.api_key == "test-only-key"
    assert config.base_url == "https://api.deepseek.com"
    assert config.model == "deepseek-v4-flash"
    assert config.thinking_enabled is True
    assert config.max_iterations == 60
    assert config.command_timeout_seconds == 30.0
    assert config.context_window_tokens is None
    assert config.max_output_tokens == 32_768
    assert config.context_effective_ratio == 0.90
    assert config.compaction_trigger_ratio == 0.80
    assert config.compaction_target_ratio == 0.50
    assert config.task_timeout_seconds is None


def test_config_accepts_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "  test-only-key  ")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "  https://gateway.example/v1/  ")
    monkeypatch.setenv("DEEPSEEK_MODEL", "  custom-model  ")
    monkeypatch.setenv("DEEPSEEK_THINKING", "disabled")
    monkeypatch.setenv("CODING_AGENT_MAX_ITERATIONS", "7")
    monkeypatch.setenv("CODING_AGENT_COMMAND_TIMEOUT", "12.5")
    monkeypatch.setenv("CODING_AGENT_CONTEXT_WINDOW_TOKENS", "131072")
    monkeypatch.setenv("CODING_AGENT_MAX_OUTPUT_TOKENS", "16384")
    monkeypatch.setenv("CODING_AGENT_CONTEXT_EFFECTIVE_RATIO", "0.85")
    monkeypatch.setenv("CODING_AGENT_COMPACTION_TRIGGER_RATIO", "0.70")
    monkeypatch.setenv("CODING_AGENT_COMPACTION_TARGET_RATIO", "0.40")
    monkeypatch.setenv("CODING_AGENT_TASK_TIMEOUT", "900")

    config = AgentConfig.from_env()

    assert config.api_key == "test-only-key"
    assert config.base_url == "https://gateway.example/v1"
    assert config.model == "custom-model"
    assert config.thinking_enabled is False
    assert config.max_iterations == 7
    assert config.command_timeout_seconds == 12.5
    assert config.context_window_tokens == 131_072
    assert config.max_output_tokens == 16_384
    assert config.context_effective_ratio == 0.85
    assert config.compaction_trigger_ratio == 0.70
    assert config.compaction_target_ratio == 0.40
    assert config.task_timeout_seconds == 900.0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("enabled", True),
        ("true", True),
        ("1", True),
        ("on", True),
        ("disabled", False),
        ("false", False),
        ("0", False),
        ("off", False),
    ],
)
def test_config_parses_thinking_switch(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    expected: bool,
) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only-key")
    monkeypatch.setenv("DEEPSEEK_THINKING", value)

    config = AgentConfig.from_env()

    assert config.thinking_enabled is expected


def test_config_treats_zero_task_timeout_as_unlimited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only-key")
    monkeypatch.setenv("CODING_AGENT_TASK_TIMEOUT", "0")

    config = AgentConfig.from_env()

    assert config.task_timeout_seconds is None


def test_config_treats_blank_optional_values_as_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "   ")
    monkeypatch.setenv("DEEPSEEK_MODEL", "   ")
    monkeypatch.setenv("CODING_AGENT_MAX_ITERATIONS", "   ")
    monkeypatch.setenv("CODING_AGENT_COMMAND_TIMEOUT", "   ")

    config = AgentConfig.from_env()

    assert config.base_url == "https://api.deepseek.com"
    assert config.model == "deepseek-v4-flash"
    assert config.max_iterations == 60
    assert config.command_timeout_seconds == 30.0


def test_config_rejects_base_url_that_becomes_empty_after_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "/")

    with pytest.raises(ConfigurationError, match="DEEPSEEK_BASE_URL"):
        AgentConfig.from_env()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CODING_AGENT_MAX_ITERATIONS", "zero"),
        ("CODING_AGENT_MAX_ITERATIONS", "0"),
        ("CODING_AGENT_COMMAND_TIMEOUT", "nan"),
        ("CODING_AGENT_COMMAND_TIMEOUT", "0"),
        ("CODING_AGENT_CONTEXT_WINDOW_TOKENS", "0"),
        ("CODING_AGENT_MAX_OUTPUT_TOKENS", "0"),
        ("CODING_AGENT_CONTEXT_EFFECTIVE_RATIO", "1"),
        ("CODING_AGENT_COMPACTION_TRIGGER_RATIO", "0"),
        ("CODING_AGENT_COMPACTION_TARGET_RATIO", "nan"),
        ("CODING_AGENT_TASK_TIMEOUT", "-1"),
        ("DEEPSEEK_THINKING", "sometimes"),
    ],
)
def test_config_rejects_invalid_environment_values(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only-key")
    monkeypatch.setenv(name, value)

    with pytest.raises(ConfigurationError, match=name):
        AgentConfig.from_env()


def test_config_repr_does_not_disclose_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "never-show-this-secret")

    config = AgentConfig.from_env()

    assert "never-show-this-secret" not in repr(config)


def test_project_env_loads_known_values_without_overriding_process_environment(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            (
                "DEEPSEEK_API_KEY=file-key",
                "DEEPSEEK_MODEL=file-model",
                "DEEPSEEK_THINKING=disabled",
                "CODING_AGENT_MAX_ITERATIONS=9",
                "UNRELATED_SECRET=must-not-load",
            )
        ),
        encoding="utf-8",
    )
    process_environment = {
        "DEEPSEEK_MODEL": "process-model",
        "DEEPSEEK_THINKING": "disabled",
        "CODING_AGENT_COMMAND_TIMEOUT": "7.5",
        "PATH": "process-path",
    }

    loaded = config_module.load_project_environment(
        environ=process_environment,
        env_file=env_file,
    )

    assert loaded == {
        "DEEPSEEK_API_KEY": "file-key",
        "DEEPSEEK_MODEL": "process-model",
        "DEEPSEEK_THINKING": "disabled",
        "CODING_AGENT_MAX_ITERATIONS": "9",
        "CODING_AGENT_COMMAND_TIMEOUT": "7.5",
    }
    assert process_environment == {
        "DEEPSEEK_MODEL": "process-model",
        "DEEPSEEK_THINKING": "disabled",
        "CODING_AGENT_COMMAND_TIMEOUT": "7.5",
        "PATH": "process-path",
    }


def test_project_env_removes_matching_value_quotes(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DEEPSEEK_API_KEY=\"double-quoted-key\"\nDEEPSEEK_MODEL='single-quoted-model'\n",
        encoding="utf-8",
    )

    loaded = config_module.load_project_environment(environ={}, env_file=env_file)

    assert loaded["DEEPSEEK_API_KEY"] == "double-quoted-key"
    assert loaded["DEEPSEEK_MODEL"] == "single-quoted-model"
