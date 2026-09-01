"""Environment-backed runtime configuration without credential persistence."""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path

DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-v4-flash"
DEFAULT_THINKING_ENABLED = True
DEFAULT_MAX_ITERATIONS = 60
DEFAULT_COMMAND_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_OUTPUT_TOKENS = 32_768
DEFAULT_CONTEXT_EFFECTIVE_RATIO = 0.90
DEFAULT_COMPACTION_TRIGGER_RATIO = 0.80
DEFAULT_COMPACTION_TARGET_RATIO = 0.50
PROJECT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
_CONFIG_ENV_NAMES = (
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
)


class ConfigurationError(ValueError):
    """Raised before the agent loop when runtime configuration is invalid."""


def load_project_environment(
    environ: Mapping[str, str] | None = None,
    env_file: str | PathLike[str] | None = None,
) -> dict[str, str]:
    source = os.environ if environ is None else environ
    path = PROJECT_ENV_FILE if env_file is None else Path(env_file)
    loaded: dict[str, str] = {}
    if path.is_file():
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            name, separator, raw_value = line.partition("=")
            if not separator:
                continue
            normalized_name = name.strip()
            if normalized_name in _CONFIG_ENV_NAMES:
                loaded[normalized_name] = _normalize_env_file_value(raw_value)
    for name in _CONFIG_ENV_NAMES:
        if name in source:
            loaded[name] = source[name]
    return loaded


def _normalize_env_file_value(raw_value: str) -> str:
    value = raw_value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


@dataclass(frozen=True, slots=True)
class AgentConfig:
    api_key: str = field(repr=False)
    base_url: str = DEFAULT_DEEPSEEK_BASE_URL
    model: str = DEFAULT_DEEPSEEK_MODEL
    thinking_enabled: bool = DEFAULT_THINKING_ENABLED
    max_iterations: int = DEFAULT_MAX_ITERATIONS
    command_timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS
    context_window_tokens: int | None = None
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    context_effective_ratio: float = DEFAULT_CONTEXT_EFFECTIVE_RATIO
    compaction_trigger_ratio: float = DEFAULT_COMPACTION_TRIGGER_RATIO
    compaction_target_ratio: float = DEFAULT_COMPACTION_TARGET_RATIO
    task_timeout_seconds: float | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> AgentConfig:
        source = os.environ if environ is None else environ
        api_key = source.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            raise ConfigurationError("DEEPSEEK_API_KEY must be set and non-empty")

        base_url = _optional_text(
            source,
            "DEEPSEEK_BASE_URL",
            DEFAULT_DEEPSEEK_BASE_URL,
        ).rstrip("/")
        if not base_url:
            raise ConfigurationError("DEEPSEEK_BASE_URL must not normalize to empty")
        model = _optional_text(source, "DEEPSEEK_MODEL", DEFAULT_DEEPSEEK_MODEL)
        thinking_enabled = _boolean(
            source,
            "DEEPSEEK_THINKING",
            DEFAULT_THINKING_ENABLED,
        )
        max_iterations = _positive_int(
            source,
            "CODING_AGENT_MAX_ITERATIONS",
            DEFAULT_MAX_ITERATIONS,
        )
        command_timeout_seconds = _positive_float(
            source,
            "CODING_AGENT_COMMAND_TIMEOUT",
            DEFAULT_COMMAND_TIMEOUT_SECONDS,
        )
        context_window_tokens = _optional_positive_int(
            source,
            "CODING_AGENT_CONTEXT_WINDOW_TOKENS",
        )
        max_output_tokens = _positive_int(
            source,
            "CODING_AGENT_MAX_OUTPUT_TOKENS",
            DEFAULT_MAX_OUTPUT_TOKENS,
        )
        context_effective_ratio = _ratio(
            source,
            "CODING_AGENT_CONTEXT_EFFECTIVE_RATIO",
            DEFAULT_CONTEXT_EFFECTIVE_RATIO,
        )
        compaction_trigger_ratio = _ratio(
            source,
            "CODING_AGENT_COMPACTION_TRIGGER_RATIO",
            DEFAULT_COMPACTION_TRIGGER_RATIO,
        )
        compaction_target_ratio = _ratio(
            source,
            "CODING_AGENT_COMPACTION_TARGET_RATIO",
            DEFAULT_COMPACTION_TARGET_RATIO,
        )
        if compaction_target_ratio >= compaction_trigger_ratio:
            raise ConfigurationError(
                "CODING_AGENT_COMPACTION_TARGET_RATIO must be below "
                "CODING_AGENT_COMPACTION_TRIGGER_RATIO"
            )
        task_timeout_seconds = _optional_timeout(
            source,
            "CODING_AGENT_TASK_TIMEOUT",
        )
        return cls(
            api_key=api_key,
            base_url=base_url,
            model=model,
            thinking_enabled=thinking_enabled,
            max_iterations=max_iterations,
            command_timeout_seconds=command_timeout_seconds,
            context_window_tokens=context_window_tokens,
            max_output_tokens=max_output_tokens,
            context_effective_ratio=context_effective_ratio,
            compaction_trigger_ratio=compaction_trigger_ratio,
            compaction_target_ratio=compaction_target_ratio,
            task_timeout_seconds=task_timeout_seconds,
        )


def _optional_text(source: Mapping[str, str], name: str, default: str) -> str:
    value = source.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def _positive_int(source: Mapping[str, str], name: str, default: int) -> int:
    raw = source.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a positive integer") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be a positive integer")
    return value


def _boolean(source: Mapping[str, str], name: str, default: bool) -> bool:
    raw = source.get(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in {"enabled", "true", "1", "on"}:
        return True
    if normalized in {"disabled", "false", "0", "off"}:
        return False
    raise ConfigurationError(f"{name} must be enabled/disabled, true/false, 1/0, or on/off")


def _positive_float(source: Mapping[str, str], name: str, default: float) -> float:
    raw = source.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a finite positive number") from exc
    if not math.isfinite(value) or value <= 0:
        raise ConfigurationError(f"{name} must be a finite positive number")
    return value


def _optional_positive_int(source: Mapping[str, str], name: str) -> int | None:
    raw = source.get(name)
    if raw is None or not raw.strip():
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a positive integer") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be a positive integer")
    return value


def _ratio(source: Mapping[str, str], name: str, default: float) -> float:
    raw = source.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be finite and between zero and one") from exc
    if not math.isfinite(value) or not 0 < value < 1:
        raise ConfigurationError(f"{name} must be finite and between zero and one")
    return value


def _optional_timeout(source: Mapping[str, str], name: str) -> float | None:
    raw = source.get(name)
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be zero or a finite positive number") from exc
    if not math.isfinite(value) or value < 0:
        raise ConfigurationError(f"{name} must be zero or a finite positive number")
    return None if value == 0 else value
