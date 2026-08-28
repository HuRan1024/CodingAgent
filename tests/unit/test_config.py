from pathlib import Path

import pytest

import coding_agent.config as config_module
from coding_agent.config import AgentConfig, ConfigurationError


def _clear_config_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "DEEPSEEK_MODEL",
        "CODING_AGENT_MAX_ITERATIONS",
        "CODING_AGENT_COMMAND_TIMEOUT",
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
    assert config.max_iterations == 20
    assert config.command_timeout_seconds == 30.0


def test_config_accepts_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_config_environment(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "  test-only-key  ")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "  https://gateway.example/v1/  ")
    monkeypatch.setenv("DEEPSEEK_MODEL", "  custom-model  ")
    monkeypatch.setenv("CODING_AGENT_MAX_ITERATIONS", "7")
    monkeypatch.setenv("CODING_AGENT_COMMAND_TIMEOUT", "12.5")

    config = AgentConfig.from_env()

    assert config.api_key == "test-only-key"
    assert config.base_url == "https://gateway.example/v1"
    assert config.model == "custom-model"
    assert config.max_iterations == 7
    assert config.command_timeout_seconds == 12.5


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
    assert config.max_iterations == 20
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
                "CODING_AGENT_MAX_ITERATIONS=9",
                "UNRELATED_SECRET=must-not-load",
            )
        ),
        encoding="utf-8",
    )
    process_environment = {
        "DEEPSEEK_MODEL": "process-model",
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
        "CODING_AGENT_MAX_ITERATIONS": "9",
        "CODING_AGENT_COMMAND_TIMEOUT": "7.5",
    }
    assert process_environment == {
        "DEEPSEEK_MODEL": "process-model",
        "CODING_AGENT_COMMAND_TIMEOUT": "7.5",
        "PATH": "process-path",
    }


def test_project_env_removes_matching_value_quotes(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        'DEEPSEEK_API_KEY="double-quoted-key"\n'
        "DEEPSEEK_MODEL='single-quoted-model'\n",
        encoding="utf-8",
    )

    loaded = config_module.load_project_environment(environ={}, env_file=env_file)

    assert loaded["DEEPSEEK_API_KEY"] == "double-quoted-key"
    assert loaded["DEEPSEEK_MODEL"] == "single-quoted-model"
