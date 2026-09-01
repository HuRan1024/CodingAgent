"""Build durable active-task checkpoints without trusting model-authored facts."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence

from coding_agent.models.types import JsonValue, MessageRole
from coding_agent.session import ActiveTaskCheckpoint, SessionState


class ContextCompactor:
    def __init__(self, *, keep_recent_groups: int = 4) -> None:
        if type(keep_recent_groups) is not int or keep_recent_groups < 1:
            raise ValueError("keep_recent_groups must be a positive integer")
        self.keep_recent_groups = keep_recent_groups

    def compact(
        self,
        state: SessionState,
        *,
        files_changed: Sequence[str] = (),
        verification_commands: Sequence[str] = (),
        verification_results: Sequence[str] = (),
        completed_tool_call_ids: Sequence[str] = (),
        semantic: Mapping[str, object] | None = None,
        target_tokens: int | None = None,
    ) -> ActiveTaskCheckpoint:
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")
        start = state.active_task_start_index
        if start is None or start >= len(state.messages):
            raise ValueError("cannot compact without an active task")
        previous = state.active_checkpoint
        original_request = (
            previous.original_request
            if previous is not None
            else _original_request(state, start)
        )
        scan_start = max(start + 1, previous.compacted_through_message_index if previous else 0)
        group_starts = _interaction_group_starts(state, scan_start)
        boundary = (
            group_starts[-self.keep_recent_groups]
            if len(group_starts) > self.keep_recent_groups
            else scan_start
        )
        if target_tokens is not None:
            if type(target_tokens) is not int or target_tokens <= 0:
                raise ValueError("target_tokens must be a positive integer or None")
            candidates = [start for start in group_starts if start >= boundary]
            candidates.append(len(state.messages))
            for candidate in candidates:
                boundary = candidate
                if _estimate_suffix_tokens(state, boundary) <= target_tokens:
                    break
        decisions, pending, next_action = _semantic_fields(semantic)
        changed = _strings(files_changed, "files_changed")
        commands = _strings(verification_commands, "verification_commands")
        results = _strings(verification_results, "verification_results")
        call_ids = _strings(completed_tool_call_ids, "completed_tool_call_ids")
        facts = [*(f"已修改文件：{path}" for path in changed)]
        facts.extend(f"验证命令：{command}" for command in commands[-4:])
        facts.extend(f"验证结果：{result}" for result in results[-4:])
        return ActiveTaskCheckpoint(
            original_request=original_request,
            phase=state.phase,
            plan=list(state.current_plan),
            plan_signature=_plan_signature(state),
            execution_cycle=state.execution_cycle,
            cycle_iteration=state.iteration_count,
            cumulative_iterations=state.cumulative_iteration_count,
            compacted_through_message_index=boundary,
            compaction_count=1 if previous is None else previous.compaction_count + 1,
            files_changed=changed,
            verification_commands=commands,
            verification_results=results,
            recent_errors=_recent_errors(state),
            completed_tool_call_ids=call_ids,
            authoritative_facts=facts,
            design_decisions=decisions,
            pending_items=pending,
            next_action=next_action,
        )


def _original_request(state: SessionState, start: int) -> str:
    for message in state.messages[start:]:
        if message.role is MessageRole.USER and message.content:
            return message.content
    raise ValueError("active task has no user request")


def _interaction_group_starts(state: SessionState, start: int) -> list[int]:
    starts: list[int] = []
    index = start
    while index < len(state.messages):
        starts.append(index)
        message = state.messages[index]
        if message.role is MessageRole.ASSISTANT and message.tool_calls:
            call_ids = {call.id for call in message.tool_calls}
            index += 1
            while (
                index < len(state.messages)
                and state.messages[index].role is MessageRole.TOOL
                and state.messages[index].tool_call_id in call_ids
            ):
                index += 1
            continue
        index += 1
    return starts


def _semantic_fields(
    semantic: Mapping[str, object] | None,
) -> tuple[list[str], list[str], str | None]:
    if semantic is None:
        return [], [], None
    decisions = _optional_strings(semantic.get("design_decisions"), "design_decisions")
    pending = _optional_strings(semantic.get("pending_items"), "pending_items")
    raw_next = semantic.get("next_action")
    next_action = raw_next.strip() if isinstance(raw_next, str) and raw_next.strip() else None
    return decisions[-8:], pending[-8:], next_action


def _optional_strings(value: object, name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise TypeError(f"semantic {name} must contain only strings")
    return [item.strip() for item in value if item.strip()]


def _strings(values: Sequence[str], name: str) -> list[str]:
    if isinstance(values, (str, bytes)) or any(not isinstance(item, str) for item in values):
        raise TypeError(f"{name} must contain only strings")
    return list(dict.fromkeys(value for value in values if value))


def _recent_errors(state: SessionState) -> list[str]:
    errors: list[str] = []
    for message in reversed(state.messages):
        if message.role is not MessageRole.TOOL or not message.content:
            continue
        try:
            payload = json.loads(message.content)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("success") is False:
            errors.append(message.content[:1_000])
            if len(errors) == 3:
                break
    return list(reversed(errors))


def _plan_signature(state: SessionState) -> str | None:
    if not state.current_plan:
        return None
    structure: JsonValue = [
        {
            "id": item.id,
            "description": item.description,
            "verification": item.verification,
        }
        for item in state.current_plan
    ]
    encoded = json.dumps(
        structure,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _estimate_suffix_tokens(state: SessionState, boundary: int) -> int:
    encoded = json.dumps(
        [message.to_dict() for message in state.messages[boundary:]],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return max((len(encoded) + 3) // 4, (len(encoded.encode("utf-8")) + 2) // 3)
