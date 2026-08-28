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
DEFAULT_MAX_ITERATIONS = 20
DEFAULT_COMMAND_TIMEOUT_SECONDS = 30.0
PROJECT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
_CONFIG_ENV_NAMES = (
    "DEEPSEEK_API_KEY",
    "DEEPSEEK_BASE_URL",
    "DEEPSEEK_MODEL",
    "CODING_AGENT_MAX_ITERATIONS",
    "CODING_AGENT_COMMAND_TIMEOUT",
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
    max_iterations: int = DEFAULT_MAX_ITERATIONS
    command_timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS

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
        return cls(
            api_key=api_key,
            base_url=base_url,
            model=model,
            max_iterations=max_iterations,
            command_timeout_seconds=command_timeout_seconds,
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
