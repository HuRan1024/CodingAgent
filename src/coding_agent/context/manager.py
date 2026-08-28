"""Deterministic construction of bounded model context."""

from __future__ import annotations

import json
import math

from coding_agent.models.types import JsonValue, Message, MessageRole
from coding_agent.session import SessionState


class ConversationManager:
    def __init__(
        self,
        *,
        max_context_chars: int = 60_000,
        target_ratio: float = 0.75,
        max_tool_message_chars: int = 8_000,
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
        self.max_context_chars = max_context_chars
        self.target_ratio = float(target_ratio)
        self.max_tool_message_chars = max_tool_message_chars

    def build_context(self, state: SessionState) -> list[Message]:
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")

        systems = [
            _clone_message(message)
            for message in state.messages
            if message.role is MessageRole.SYSTEM
        ]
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

        summaries = _render_summaries(state)
        selected_summary: Message | None = None
        if summaries is not None:
            summary_chars = _estimate_message(summaries)
            if selected_chars + summary_chars <= target_chars:
                selected_summary = summaries
                selected_chars += summary_chars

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
            and (
                state.active_task_start_index is None
                or index < state.active_task_start_index
            )
        )
        state.context_statistics = {
            "budget_chars": self.max_context_chars,
            "target_chars": target_chars,
            "estimated_chars": estimated_chars,
            "omitted_messages": (
                prior_raw_count
                + len(interactions)
                - selected_interaction_count
            ),
            "truncated_tool_messages": truncated_tool_messages,
            "exhausted": mandatory_chars > self.max_context_chars,
        }
        return context


def _clone_message(message: Message) -> Message:
    return Message.from_dict(message.to_dict())


def _estimate_message(message: Message) -> int:
    size = len(message.role.value) + len(message.content or "")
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
                item
                for item in messages[index + 1 :]
                if item.role is not MessageRole.SYSTEM
            ]
            return _clone_message(message), interactions
    return None, [
        message for message in messages if message.role is not MessageRole.SYSTEM
    ]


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
    return Message(role=MessageRole.SYSTEM, content=f"Current plan:\n{content}")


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


def _render_summaries(state: SessionState) -> Message | None:
    if not state.task_summaries:
        return None
    content = json.dumps(
        [summary.to_dict() for summary in state.task_summaries],
        ensure_ascii=False,
        sort_keys=True,
    )
    return Message(
        role=MessageRole.SYSTEM,
        content=f"Completed task summaries:\n{content}",
    )
