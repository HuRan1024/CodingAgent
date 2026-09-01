"""Deterministic construction of bounded model context."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from enum import StrEnum

from coding_agent.models.capabilities import ModelCapabilities
from coding_agent.models.types import JsonValue, Message, MessageRole
from coding_agent.session import SessionState

CODING_AGENT_SYSTEM_PROMPT = (
    "You are CodingAgent, a Linux-first coding agent operating inside one workspace.\n"
    "CRITICAL LANGUAGE RULE: detect the language of the user's latest task and use it "
    "for every user-facing assistant message and every natural-language tool argument, "
    "including plan descriptions, verification text, questions, options, summaries, and "
    "status updates. Never switch languages during a task. For a Chinese task, all such "
    "text must be Chinese; only code, commands, paths, JSON keys, and required technical "
    "identifiers may remain in English.\n"
    "Follow the plan-execute-verify workflow and treat tool results as the source of "
    "truth.\n\n"
    "- A task starts in plan mode. You may inspect with list_directory, read_file, and "
    "search_text, update the plan, submit it, or ask the user a question. Do not mutate "
    "files or run commands in plan mode.\n"
    "- Maintain a nonempty, verifiable plan with update_plan. When its structure is ready, "
    "call submit_plan and wait for the user's decision. Do not combine submit_plan with "
    "tools that depend on approval in the same response.\n"
    "- Plan status rules are strict: use pending -> in_progress -> completed, and keep at "
    "most one in_progress item. New items may start as pending, in_progress, or blocked but "
    "never completed. A blocked item must return to pending or in_progress before completed; "
    "a completed item may stay completed or reopen as in_progress. Complete the current item "
    "and start the next item in the same update when advancing. Do not add a meta plan item "
    "for creating, updating, or submitting the plan; plan items describe task work. If "
    "exploration finished before the first plan, omit that finished exploration instead of "
    "adding a new completed item.\n"
    "- After a plan is approved, a status-only update must copy every id, description, "
    "and verification exactly from the approved plan; change only status. Treat "
    "verification as the acceptance criterion, not a place for observed results. Changing "
    "description or verification revokes approval and requires submit_plan again before "
    "using execution tools or finish_task. Put observed verification evidence in "
    "finish_task.verification.\n"
    "- If context contains an interrupted-task summary, preserve its original request and "
    "combine it with the latest follow-up. Reinspect the workspace before continuing, do "
    "not repeat previous assistant prose, and never assume an unrecorded effect succeeded.\n"
    "- After approval, use the available tools to execute the plan. Request clarification "
    "with ask_user when a material choice is missing. For a bounded choice, include two to "
    "four concise options in the user's language.\n"
    "- Keep plan statuses accurate. Verify changes with focused reads or commands and use "
    "the observed results; never claim a command passed unless its tool result shows "
    "success.\n"
    "- Call finish_task only after every plan item is completed and verification succeeded. "
    "Include a concise summary, verification evidence, and honest limitations.\n"
    "- Parallel tool calls must be independent and valid in the current phase. Never invent "
    "tool results or bypass local permission decisions.\n"
    "- Keep user-facing text concise and useful. Do not expose private reasoning, "
    "credentials, or hidden protocol details, and do not describe workspace guards as a "
    "system security sandbox. Always use the language of the user's latest task for all "
    "user-facing replies, questions, plans, summaries, and status text. If the user writes "
    "in Chinese, respond entirely in Chinese except for code, commands, paths, and required "
    "technical identifiers."
)


class ContextPressure(StrEnum):
    NORMAL = "normal"
    COMPACT_REQUIRED = "compact_required"
    HARD_LIMIT = "hard_limit"


@dataclass(frozen=True, slots=True)
class ContextBuildResult:
    messages: list[Message]
    pressure: ContextPressure
    statistics: dict[str, JsonValue]


class ConversationManager:
    def __init__(
        self,
        *,
        max_context_chars: int = 60_000,
        target_ratio: float = 0.75,
        max_tool_message_chars: int = 8_000,
        system_prompt: str | None = None,
        capabilities: ModelCapabilities | None = None,
    ) -> None:
        if type(max_context_chars) is not int:
            raise TypeError("max_context_chars must be an integer")
        if max_context_chars <= 0:
            raise ValueError("max_context_chars must be positive")
        if type(target_ratio) not in (int, float):
            raise TypeError("target_ratio must be numeric")
        if not math.isfinite(target_ratio) or not 0 < target_ratio < 1:
            raise ValueError("target_ratio must be finite and between zero and one")
        if type(max_tool_message_chars) is not int:
            raise TypeError("max_tool_message_chars must be an integer")
        if max_tool_message_chars <= 0:
            raise ValueError("max_tool_message_chars must be positive")
        if system_prompt is not None:
            if not isinstance(system_prompt, str):
                raise TypeError("system_prompt must be a string or None")
            system_prompt = system_prompt.strip()
            if not system_prompt:
                raise ValueError("system_prompt must not be empty")
        self.max_context_chars = max_context_chars
        self.target_ratio = float(target_ratio)
        self.max_tool_message_chars = max_tool_message_chars
        self.system_prompt = system_prompt
        if capabilities is not None and not isinstance(capabilities, ModelCapabilities):
            raise TypeError("capabilities must be ModelCapabilities or None")
        self.capabilities = capabilities
        self._token_calibration_ratio = 1.0

    @property
    def token_calibration_ratio(self) -> float:
        return self._token_calibration_ratio

    def observe_prompt_usage(self, *, estimated_tokens: int, actual_tokens: int) -> None:
        if type(estimated_tokens) is not int or estimated_tokens <= 0:
            raise ValueError("estimated_tokens must be a positive integer")
        if type(actual_tokens) is not int or actual_tokens <= 0:
            raise ValueError("actual_tokens must be a positive integer")
        observed = actual_tokens / estimated_tokens
        bounded = min(2.0, max(0.5, observed))
        self._token_calibration_ratio = self._token_calibration_ratio * 0.25 + bounded * 0.75

    def build_context(self, state: SessionState) -> list[Message]:
        return self.build(state).messages

    def build(self, state: SessionState) -> ContextBuildResult:
        if self.capabilities is None:
            context = self._build_legacy_context(state)
            pressure = (
                ContextPressure.HARD_LIMIT
                if state.context_statistics.get("exhausted") is True
                else ContextPressure.NORMAL
            )
            return ContextBuildResult(
                messages=context,
                pressure=pressure,
                statistics=dict(state.context_statistics),
            )
        return self._build_token_context(state)

    def _build_legacy_context(self, state: SessionState) -> list[Message]:
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")

        stored_systems = [
            _clone_message(message)
            for message in state.messages
            if message.role is MessageRole.SYSTEM
        ]
        systems = (
            [Message(role=MessageRole.SYSTEM, content=self.system_prompt)]
            if self.system_prompt is not None
            else []
        )
        systems.extend(
            message for message in stored_systems if message.content != self.system_prompt
        )
        current_messages = _current_messages(state)
        current_task, interactions = _split_current_task(current_messages)
        plan = _render_plan(state)
        recent_error = _render_recent_error(
            current_messages,
            self.max_tool_message_chars,
        )
        mandatory = [
            *systems,
            *([plan] if plan is not None else []),
            *([recent_error] if recent_error is not None else []),
            *([current_task] if current_task is not None else []),
        ]

        target_chars = int(self.max_context_chars * self.target_ratio)
        mandatory_chars = sum(_estimate_message(message) for message in mandatory)
        selected_groups: list[list[Message]] = []
        selected_chars = mandatory_chars
        truncated_tool_messages = 0
        summary_budget = max(0, min(8_000, target_chars - selected_chars))
        summaries = _render_summaries(state, summary_budget)
        selected_summary: Message | None = None
        if summaries is not None:
            summary_chars = _estimate_message(summaries)
            if selected_chars + summary_chars <= target_chars:
                selected_summary = summaries
                selected_chars += summary_chars
        groups = _interaction_groups(interactions)
        for group in reversed(groups):
            bounded_group = [
                _truncate_tool_message(message, self.max_tool_message_chars)
                if message.role is MessageRole.TOOL
                else _clone_message(message)
                for message in group
            ]
            group_chars = sum(_estimate_message(message) for message in bounded_group)
            if selected_chars + group_chars > target_chars:
                continue
            selected_groups.append(bounded_group)
            selected_chars += group_chars
            truncated_tool_messages += sum(
                1
                for original, bounded in zip(group, bounded_group, strict=True)
                if original.content != bounded.content
            )
        selected_groups.reverse()

        context = [
            *systems,
            *([selected_summary] if selected_summary is not None else []),
            *([plan] if plan is not None else []),
            *([recent_error] if recent_error is not None else []),
            *([current_task] if current_task is not None else []),
            *(message for group in selected_groups for message in group),
        ]
        estimated_chars = sum(_estimate_message(message) for message in context)
        selected_interaction_count = sum(len(group) for group in selected_groups)
        prior_raw_count = sum(
            1
            for index, message in enumerate(state.messages)
            if message.role is not MessageRole.SYSTEM
            and (state.active_task_start_index is None or index < state.active_task_start_index)
        )
        state.context_statistics = {
            "budget_chars": self.max_context_chars,
            "target_chars": target_chars,
            "estimated_chars": estimated_chars,
            "omitted_messages": (prior_raw_count + len(interactions) - selected_interaction_count),
            "truncated_tool_messages": truncated_tool_messages,
            "exhausted": mandatory_chars > self.max_context_chars,
        }
        return context

    def _build_token_context(self, state: SessionState) -> ContextBuildResult:
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")
        assert self.capabilities is not None
        stored_calibration = state.context_statistics.get("token_calibration_ratio")
        if (
            self._token_calibration_ratio == 1.0
            and type(stored_calibration) in (int, float)
            and math.isfinite(stored_calibration)
            and 0.5 <= stored_calibration <= 2.0
        ):
            self._token_calibration_ratio = float(stored_calibration)
        systems = _system_messages(state, self.system_prompt)
        current_task, interactions = _checkpoint_aware_current_task(state)
        checkpoint = _render_active_checkpoint(state)
        plan = _render_plan(state)
        recent_error = _render_recent_error(interactions, self.max_tool_message_chars)
        mandatory = [
            *systems,
            *([checkpoint] if checkpoint is not None else []),
            *([plan] if plan is not None else []),
            *([recent_error] if recent_error is not None else []),
            *([current_task] if current_task is not None else []),
        ]
        bounded_groups = [
            [
                _truncate_tool_message(message, self.max_tool_message_chars)
                if message.role is MessageRole.TOOL
                else _clone_message(message)
                for message in group
            ]
            for group in _interaction_groups(interactions)
        ]
        summary = _render_summaries(state, 8_000)
        summary_tokens = self._calibrated_tokens(
            0 if summary is None else _estimate_message_tokens(summary)
        )
        mandatory_tokens = self._calibrated_tokens(
            sum(_estimate_message_tokens(message) for message in mandatory)
        )
        group_tokens = [
            self._calibrated_tokens(sum(_estimate_message_tokens(message) for message in group))
            for group in bounded_groups
        ]
        uncompacted_tokens = mandatory_tokens + summary_tokens + sum(group_tokens)
        budget = self.capabilities.budget
        pressure = (
            ContextPressure.HARD_LIMIT
            if mandatory_tokens > budget.hard_input_tokens
            else ContextPressure.COMPACT_REQUIRED
            if uncompacted_tokens >= budget.compact_trigger_tokens
            else ContextPressure.NORMAL
        )
        selected: list[list[Message]] = []
        selected_tokens = mandatory_tokens
        selected_summary: Message | None = None
        if (
            summary is not None
            and selected_tokens + summary_tokens <= budget.effective_input_tokens
        ):
            selected_summary = summary
            selected_tokens += summary_tokens
        for group, size in reversed(list(zip(bounded_groups, group_tokens, strict=True))):
            if selected_tokens + size > budget.effective_input_tokens:
                continue
            selected.append(group)
            selected_tokens += size
        selected.reverse()
        messages = [
            *systems,
            *([selected_summary] if selected_summary is not None else []),
            *([checkpoint] if checkpoint is not None else []),
            *([plan] if plan is not None else []),
            *([recent_error] if recent_error is not None else []),
            *([current_task] if current_task is not None else []),
            *(message for group in selected for message in group),
        ]
        selected_count = sum(len(group) for group in selected)
        statistics: dict[str, JsonValue] = {
            "budget_tokens": budget.hard_input_tokens,
            "effective_input_tokens": budget.effective_input_tokens,
            "compact_trigger_tokens": budget.compact_trigger_tokens,
            "compact_target_tokens": budget.compact_target_tokens,
            "estimated_tokens": self._calibrated_tokens(
                sum(_estimate_message_tokens(message) for message in messages)
            ),
            "estimated_uncompacted_tokens": uncompacted_tokens,
            "omitted_messages": len(interactions) - selected_count,
            "truncated_tool_messages": sum(
                1
                for original_group, bounded_group in zip(
                    _interaction_groups(interactions), bounded_groups, strict=True
                )
                for original, bounded in zip(original_group, bounded_group, strict=True)
                if original.content != bounded.content
            ),
            "pressure": pressure.value,
            "exhausted": pressure is ContextPressure.HARD_LIMIT,
            "context_window_tokens": self.capabilities.context_window_tokens,
            "max_output_tokens": self.capabilities.max_output_tokens,
            "capability_source": self.capabilities.source,
            "token_calibration_ratio": round(self._token_calibration_ratio, 4),
            "execution_cycle": state.execution_cycle,
            "cumulative_iterations": state.cumulative_iteration_count,
            "compaction_count": (
                0 if state.active_checkpoint is None else state.active_checkpoint.compaction_count
            ),
        }
        state.context_statistics = dict(statistics)
        return ContextBuildResult(messages=messages, pressure=pressure, statistics=statistics)

    def _calibrated_tokens(self, raw_tokens: int) -> int:
        if raw_tokens <= 0:
            return 0
        return max(1, math.ceil(raw_tokens * self._token_calibration_ratio))


def _clone_message(message: Message) -> Message:
    return Message.from_dict(message.to_dict())


def _system_messages(state: SessionState, system_prompt: str | None) -> list[Message]:
    stored = [
        _clone_message(message) for message in state.messages if message.role is MessageRole.SYSTEM
    ]
    systems = (
        [Message(role=MessageRole.SYSTEM, content=system_prompt)]
        if system_prompt is not None
        else []
    )
    systems.extend(message for message in stored if message.content != system_prompt)
    return systems


def _checkpoint_aware_current_task(
    state: SessionState,
) -> tuple[Message | None, list[Message]]:
    checkpoint = state.active_checkpoint
    if checkpoint is None:
        return _split_current_task(_current_messages(state))
    boundary = min(checkpoint.compacted_through_message_index, len(state.messages))
    interactions = [
        _clone_message(message)
        for message in state.messages[boundary:]
        if message.role is not MessageRole.SYSTEM
    ]
    return Message(role=MessageRole.USER, content=checkpoint.original_request), interactions


def _render_active_checkpoint(state: SessionState) -> Message | None:
    checkpoint = state.active_checkpoint
    if checkpoint is None:
        return None
    content = json.dumps(checkpoint.to_dict(), ensure_ascii=False, sort_keys=True)
    heading = (
        "活动任务检查点（结构化事实优先，请从下一步继续，不要重复旧回复）："
        if _contains_chinese(content)
        else "Active task checkpoint. Structured facts are authoritative; continue from "
        "the next action without repeating prior prose:"
    )
    return Message(role=MessageRole.SYSTEM, content=f"{heading}\n{content}")


def _estimate_message(message: Message) -> int:
    size = len(message.role.value) + len(message.content or "")
    size += len(message.reasoning_content or "")
    size += len(message.tool_call_id or "")
    for call in message.tool_calls:
        size += len(call.id) + len(call.name)
        size += len(
            json.dumps(
                call.arguments,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        )
    return size


def _estimate_message_tokens(message: Message) -> int:
    encoded = json.dumps(
        message.to_dict(),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    character_estimate = (len(encoded) + 3) // 4
    byte_estimate = (len(encoded.encode("utf-8")) + 2) // 3
    return max(character_estimate, byte_estimate) + 4


def _truncate_tool_message(message: Message, maximum: int) -> Message:
    if message.role is not MessageRole.TOOL or len(message.content or "") <= maximum:
        return _clone_message(message)
    content = message.content or ""
    head_chars = maximum // 2
    tail_chars = maximum - head_chars
    payload: dict[str, JsonValue] = {
        "truncated": True,
        "original_chars": len(content),
        "head": content[:head_chars],
        "tail": content[-tail_chars:],
    }
    return Message(
        role=MessageRole.TOOL,
        content=json.dumps(payload, ensure_ascii=False, sort_keys=True),
        tool_call_id=message.tool_call_id,
    )


def _current_messages(state: SessionState) -> list[Message]:
    if state.active_task_start_index is None:
        return []
    return state.messages[state.active_task_start_index :]


def _split_current_task(
    messages: list[Message],
) -> tuple[Message | None, list[Message]]:
    for index, message in enumerate(messages):
        if message.role is MessageRole.USER:
            interactions = [
                item for item in messages[index + 1 :] if item.role is not MessageRole.SYSTEM
            ]
            return _clone_message(message), interactions
    return None, [message for message in messages if message.role is not MessageRole.SYSTEM]


def _interaction_groups(messages: list[Message]) -> list[list[Message]]:
    groups: list[list[Message]] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        if message.role is MessageRole.ASSISTANT and message.tool_calls:
            call_ids = {call.id for call in message.tool_calls}
            group = [message]
            index += 1
            while (
                index < len(messages)
                and messages[index].role is MessageRole.TOOL
                and messages[index].tool_call_id in call_ids
            ):
                group.append(messages[index])
                index += 1
            groups.append(group)
            continue
        groups.append([message])
        index += 1
    return groups


def _render_plan(state: SessionState) -> Message | None:
    if not state.current_plan:
        return None
    content = json.dumps(
        [item.to_dict() for item in state.current_plan],
        ensure_ascii=False,
        sort_keys=True,
    )
    chinese = _contains_chinese(content)
    if state.phase.value in {"executing", "verifying"}:
        heading = (
            "当前计划已获批准；除非计划结构发生变化，否则请直接继续执行，不要重新提交："
            if chinese
            else "Current approved plan; continue execution without resubmitting it unless "
            "its structure changes:"
        )
    else:
        heading = "当前计划：" if chinese else "Current plan:"
    return Message(role=MessageRole.SYSTEM, content=f"{heading}\n{content}")


def _render_recent_error(
    messages: list[Message],
    maximum: int,
) -> Message | None:
    for message in reversed(messages):
        if message.role is not MessageRole.TOOL or message.content is None:
            continue
        try:
            payload = json.loads(message.content)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict) or payload.get("success") is not False:
            continue
        bounded = _truncate_tool_message(message, maximum)
        return Message(
            role=MessageRole.SYSTEM,
            content=f"Recent error:\n{bounded.content}",
        )
    return None


def _render_summaries(state: SessionState, maximum: int) -> Message | None:
    if not state.task_summaries or maximum <= 0:
        return None
    indexes = [0]
    indexes.extend(range(max(1, len(state.task_summaries) - 2), len(state.task_summaries)))
    selected: list[dict[str, JsonValue]] = []
    for index in dict.fromkeys(indexes):
        candidate = _compact_summary(state.task_summaries[index])
        tentative = json.dumps([*selected, candidate], ensure_ascii=False, sort_keys=True)
        if len(tentative) <= maximum:
            selected.append(candidate)
    if not selected:
        return None
    content = json.dumps(selected, ensure_ascii=False, sort_keys=True)
    heading = (
        "之前的任务摘要（含中断工作）："
        if _contains_chinese(content)
        else "Prior task summaries, including interrupted work:"
    )
    return Message(
        role=MessageRole.SYSTEM,
        content=f"{heading}\n{content}",
    )


def _compact_summary(summary) -> dict[str, JsonValue]:
    return {
        "user_request": _clip_text(summary.user_request, 600),
        "result": _clip_text(summary.result, 600),
        "files_changed": [_clip_text(value, 120) for value in summary.files_changed[-5:]],
        "verification_commands": [
            _clip_text(value, 200) for value in summary.verification_commands[-2:]
        ],
        "recent_verification": [
            _clip_text(value, 240) for value in summary.verification_results[-2:]
        ],
        "verification_observation_count": len(summary.verification_results),
        "limitations": [_clip_text(value, 200) for value in summary.limitations[-2:]],
    }


def _clip_text(value: str, maximum: int) -> str:
    if len(value) <= maximum:
        return value
    head = maximum // 2
    tail = maximum - head
    return f"{value[:head]}…{value[-tail:]}"


def _contains_chinese(value: str) -> bool:
    return any("\u4e00" <= character <= "\u9fff" for character in value)
