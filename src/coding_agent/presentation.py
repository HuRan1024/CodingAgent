"""Concise, frontend-independent rendering for user-visible session state."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import Enum
from typing import Protocol

from coding_agent.models.types import JsonValue


class PlanDisplayItem(Protocol):
    description: str
    status: object
    verification: str


def format_plan(items: Sequence[PlanDisplayItem]) -> str:
    if not items:
        return "No active plan."
    lines = ["Plan:"]
    for item in items:
        status = item.status.value if isinstance(item.status, Enum) else str(item.status)
        lines.append(f"[{status}] {item.description}")
        lines.append(f"  Verify: {item.verification}")
    return "\n".join(lines)


def format_context(statistics: Mapping[str, JsonValue]) -> str:
    if not statistics:
        return "No context statistics yet."
    estimated = _nonnegative_int(statistics.get("estimated_chars"))
    budget = _nonnegative_int(statistics.get("budget_chars"))
    omitted = _nonnegative_int(statistics.get("omitted_messages")) or 0
    truncated = _nonnegative_int(statistics.get("truncated_tool_messages")) or 0
    estimated_label = "unknown" if estimated is None else str(estimated)
    budget_label = "unknown" if budget is None else str(budget)
    lines = [f"Estimated context: {estimated_label} / {budget_label} chars"]

    usage = statistics.get("api_usage")
    if isinstance(usage, dict):
        prompt = _nonnegative_int(usage.get("prompt_tokens"))
        completion = _nonnegative_int(usage.get("completion_tokens"))
        total = _nonnegative_int(usage.get("total_tokens"))
        if prompt is not None and completion is not None and total is not None:
            lines.append(
                f"Last API usage: {prompt} prompt + {completion} completion = {total} tokens"
            )
        else:
            lines.append("Last API usage: unavailable")
    else:
        lines.append("Last API usage: unavailable")

    lines.append(
        f"Context trimming: omitted {omitted} messages; truncated {truncated} tool messages"
    )
    if statistics.get("exhausted") is True:
        lines.append("Context status: exhausted")
    return "\n".join(lines)


def format_model_retry(data: Mapping[str, JsonValue]) -> str:
    if data.get("error_type") == "incomplete_stream":
        attempt = _positive_int(data.get("attempt"))
        max_attempts = _positive_int(data.get("max_attempts"))
        if attempt is not None and max_attempts is not None and max_attempts > 1:
            return f"Model response was incomplete; retrying ({attempt}/{max_attempts - 1})."
        return "Model response was incomplete; retrying."
    return "Temporary model issue; retrying."


def format_tool_call_summary(
    tool_name: str,
    arguments: Mapping[str, JsonValue],
) -> str:
    """Build a bounded display summary without exposing content or commands."""
    if not isinstance(tool_name, str) or not tool_name:
        raise ValueError("tool_name must be a non-empty string")
    if not isinstance(arguments, Mapping):
        raise TypeError("arguments must be a mapping")
    path = _safe_inline(arguments.get("path"), fallback=".")
    summaries = {
        "list_directory": f"列出 {path}",
        "read_file": f"读取 {path}",
        "search_text": f"在 {path} 中搜索",
        "write_file": f"写入 {path}",
        "replace_text": f"修改 {path}",
        "run_command": "运行命令",
        "update_plan": "更新计划",
        "submit_plan": "提交计划",
        "ask_user": "询问用户",
        "finish_task": "完成任务",
    }
    return summaries.get(tool_name, f"调用 {tool_name}")


def format_tool_call_invocation(
    tool_name: str,
    arguments: Mapping[str, JsonValue],
) -> str:
    """Return user-requested invocation details without changing the compact summary."""
    if not isinstance(tool_name, str) or not tool_name:
        raise ValueError("tool_name must be a non-empty string")
    if not isinstance(arguments, Mapping):
        raise TypeError("arguments must be a mapping")
    if tool_name != "run_command":
        return ""
    command = arguments.get("command")
    if not isinstance(command, str) or not command.strip():
        return ""
    return f"$ {command.strip()}"


def format_interaction_prompt(
    tool_name: str,
    arguments: Mapping[str, JsonValue],
) -> str:
    """Return text that a control tool explicitly intends to show to the user."""
    if not isinstance(tool_name, str) or not tool_name:
        raise ValueError("tool_name must be a non-empty string")
    if not isinstance(arguments, Mapping):
        raise TypeError("arguments must be a mapping")
    if tool_name != "ask_user":
        return ""
    question = arguments.get("question")
    return question.strip() if isinstance(question, str) else ""


def _safe_inline(value: object, *, fallback: str) -> str:
    if not isinstance(value, str) or not value.strip():
        return fallback
    normalized = " ".join(value.split())
    return normalized if len(normalized) <= 60 else f"{normalized[:57]}..."


def _nonnegative_int(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _positive_int(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None
