"""Provider-independent model capacity and prompt budget contracts."""

from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_CONTEXT_WINDOW_TOKENS = 65_536
DEFAULT_MAX_OUTPUT_TOKENS = 32_768
DEFAULT_EFFECTIVE_CONTEXT_RATIO = 0.90
DEFAULT_COMPACTION_TRIGGER_RATIO = 0.80
DEFAULT_COMPACTION_TARGET_RATIO = 0.50
_DEEPSEEK_CONTEXT_WINDOWS = {
    "deepseek-v4-flash": 1_048_576,
    "deepseek-v4-pro": 1_048_576,
    "deepseek-v4-flash-vision-exp": 1_048_576,
}


@dataclass(frozen=True, slots=True)
class TokenBudget:
    hard_input_tokens: int
    effective_input_tokens: int
    compact_trigger_tokens: int
    compact_target_tokens: int
    protocol_reserve_tokens: int


@dataclass(frozen=True, slots=True)
class ModelCapabilities:
    context_window_tokens: int
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    effective_context_ratio: float = DEFAULT_EFFECTIVE_CONTEXT_RATIO
    compaction_trigger_ratio: float = DEFAULT_COMPACTION_TRIGGER_RATIO
    compaction_target_ratio: float = DEFAULT_COMPACTION_TARGET_RATIO
    source: str = "explicit"

    def __post_init__(self) -> None:
        _positive_int(self.context_window_tokens, "context_window_tokens")
        _positive_int(self.max_output_tokens, "max_output_tokens")
        _ratio(self.effective_context_ratio, "effective_context_ratio")
        _ratio(self.compaction_trigger_ratio, "compaction_trigger_ratio")
        _ratio(self.compaction_target_ratio, "compaction_target_ratio")
        if self.compaction_target_ratio >= self.compaction_trigger_ratio:
            raise ValueError("compaction_target_ratio must be below compaction_trigger_ratio")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("source must be a non-empty string")
        if self.max_output_tokens >= self.context_window_tokens:
            raise ValueError("max_output_tokens must be below context_window_tokens")
        if self.budget.hard_input_tokens <= 0:
            raise ValueError("model capacity leaves no input token budget")

    @property
    def budget(self) -> TokenBudget:
        protocol_reserve = max(8_192, int(self.context_window_tokens * 0.02))
        hard_input = self.context_window_tokens - self.max_output_tokens - protocol_reserve
        effective_input = int(hard_input * self.effective_context_ratio)
        return TokenBudget(
            hard_input_tokens=hard_input,
            effective_input_tokens=effective_input,
            compact_trigger_tokens=int(effective_input * self.compaction_trigger_ratio),
            compact_target_tokens=int(effective_input * self.compaction_target_ratio),
            protocol_reserve_tokens=protocol_reserve,
        )


def deepseek_model_capabilities(
    model: str,
    *,
    context_window_tokens: int | None = None,
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    effective_context_ratio: float = DEFAULT_EFFECTIVE_CONTEXT_RATIO,
    compaction_trigger_ratio: float = DEFAULT_COMPACTION_TRIGGER_RATIO,
    compaction_target_ratio: float = DEFAULT_COMPACTION_TARGET_RATIO,
) -> ModelCapabilities:
    normalized = model.strip()
    catalog_window = _DEEPSEEK_CONTEXT_WINDOWS.get(normalized)
    return ModelCapabilities(
        context_window_tokens=(
            context_window_tokens
            if context_window_tokens is not None
            else catalog_window or DEFAULT_CONTEXT_WINDOW_TOKENS
        ),
        max_output_tokens=max_output_tokens,
        effective_context_ratio=effective_context_ratio,
        compaction_trigger_ratio=compaction_trigger_ratio,
        compaction_target_ratio=compaction_target_ratio,
        source=(
            "configuration_override"
            if context_window_tokens is not None
            else "model_catalog"
            if catalog_window is not None
            else "conservative_default"
        ),
    )


def _positive_int(value: object, name: str) -> None:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer")


def _ratio(value: object, name: str) -> None:
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value < 1:
        raise ValueError(f"{name} must be finite and between zero and one")
