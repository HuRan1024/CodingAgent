"""Pure Textual-independent state reduction for the interactive workbench."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType

from coding_agent.interaction.types import InteractionRequest
from coding_agent.models.streaming import ModelStreamEventKind
from coding_agent.models.types import JsonValue
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.presentation import format_model_retry


class TimelineKind(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
    ERROR = "error"
    STATUS = "status"


@dataclass(frozen=True, slots=True)
class TimelineItem:
    key: str
    kind: TimelineKind
    title: str
    body: str = ""
    reasoning: str = ""
    status: str = ""
    details: str = ""
    expanded: bool = False


@dataclass(frozen=True, slots=True)
class PlanViewItem:
    id: str
    description: str
    status: str
    verification: str


@dataclass(frozen=True, slots=True)
class WorkbenchState:
    timeline: tuple[TimelineItem, ...] = ()
    draft_text: str = ""
    draft_reasoning: str = ""
    plan: tuple[PlanViewItem, ...] = ()
    context: Mapping[str, JsonValue] = field(default_factory=lambda: MappingProxyType({}))
    pending_interaction: InteractionRequest | None = None
    task_running: bool = False
    task_status: str = "idle"
    next_timeline_id: int = 1


def append_user_message(state: WorkbenchState, message: str) -> WorkbenchState:
    if not isinstance(state, WorkbenchState):
        raise TypeError("state must be WorkbenchState")
    if not isinstance(message, str) or not message.strip():
        raise ValueError("message must be a non-empty string")
    item = TimelineItem(
        key=f"user-{state.next_timeline_id}",
        kind=TimelineKind.USER,
        title="You",
        body=message.strip(),
        status="complete",
    )
    return replace(
        state,
        timeline=(*state.timeline, item),
        next_timeline_id=state.next_timeline_id + 1,
    )


def reduce_event(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    if not isinstance(state, WorkbenchState):
        raise TypeError("state must be WorkbenchState")
    if not isinstance(event, AgentEvent):
        raise TypeError("event must be AgentEvent")

    if event.kind is EventKind.TASK_STARTED:
        return replace(state, task_running=True, task_status="running")
    if event.kind is EventKind.MODEL_STREAM_EVENT:
        return _reduce_stream_event(state, event)
    if event.kind is EventKind.MODEL_CALL_COMPLETED:
        return _model_completed(state, event)
    if event.kind is EventKind.MODEL_CALL_FAILED:
        return _model_failure(state, event)
    if event.kind is EventKind.MODEL_RETRY:
        return _model_retry(state, event)
    if event.kind is EventKind.TOOL_CALL_STARTED:
        return _tool_started(state, event)
    if event.kind is EventKind.TOOL_CALL_COMPLETED:
        return _tool_completed(state, event)
    if event.kind is EventKind.PLAN_UPDATED:
        return _plan_updated(state, event)
    if event.kind is EventKind.CONTEXT_BUILT:
        return replace(state, context=MappingProxyType(dict(event.data)))
    if event.kind is EventKind.STATE_TRANSITION:
        target = event.data.get("to")
        return replace(state, task_status=target if isinstance(target, str) else state.task_status)
    if event.kind is EventKind.TASK_TERMINATED:
        reason = event.data.get("reason")
        return replace(
            state,
            task_running=False,
            task_status=reason if isinstance(reason, str) else "terminated",
            pending_interaction=None,
        )
    return state


def with_interaction(
    state: WorkbenchState,
    request: InteractionRequest | None,
) -> WorkbenchState:
    if not isinstance(state, WorkbenchState):
        raise TypeError("state must be WorkbenchState")
    if request is not None and not isinstance(request, InteractionRequest):
        raise TypeError("request must be InteractionRequest or None")
    cloned = None if request is None else InteractionRequest.from_dict(request.to_dict())
    return replace(state, pending_interaction=cloned)


def toggle_tool(state: WorkbenchState, call_id: str) -> WorkbenchState:
    if not isinstance(state, WorkbenchState):
        raise TypeError("state must be WorkbenchState")
    if not isinstance(call_id, str) or not call_id:
        raise ValueError("call_id must be a non-empty string")
    items = tuple(
        replace(item, expanded=not item.expanded)
        if item.kind is TimelineKind.TOOL and item.key == call_id
        else item
        for item in state.timeline
    )
    return replace(state, timeline=items)


def _reduce_stream_event(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    kind = event.data.get("kind")
    delta = event.data.get("delta")
    if not isinstance(delta, str):
        return state
    if kind == ModelStreamEventKind.TEXT_DELTA.value:
        return replace(state, draft_text=state.draft_text + delta)
    if kind == ModelStreamEventKind.REASONING_DELTA.value:
        return replace(state, draft_reasoning=state.draft_reasoning + delta)
    return state


def _finalize_draft(state: WorkbenchState) -> WorkbenchState:
    if not state.draft_text and not state.draft_reasoning:
        return state
    item = TimelineItem(
        key=f"assistant-{state.next_timeline_id}",
        kind=TimelineKind.ASSISTANT,
        title="Assistant",
        body=state.draft_text,
        reasoning=state.draft_reasoning,
        status="complete",
    )
    return replace(
        state,
        timeline=(*state.timeline, item),
        draft_text="",
        draft_reasoning="",
        next_timeline_id=state.next_timeline_id + 1,
    )


def _model_completed(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    finalized = _finalize_draft(state)
    usage = event.data.get("usage")
    if not isinstance(usage, dict):
        return finalized
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    total_tokens = usage.get("total_tokens")
    if not all(
        type(value) is int and value >= 0
        for value in (prompt_tokens, completion_tokens, total_tokens)
    ):
        return finalized
    context = dict(finalized.context)
    context["api_usage"] = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }
    return replace(finalized, context=MappingProxyType(context))


def _model_failure(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    error_type = event.data.get("error_type")
    safe_type = error_type if isinstance(error_type, str) else "unknown"
    item = TimelineItem(
        key=f"error-{state.next_timeline_id}",
        kind=TimelineKind.ERROR,
        title="Model error",
        body=f"Model request failed ({safe_type}).",
        status="failed",
    )
    return replace(
        state,
        timeline=(*state.timeline, item),
        draft_text="",
        draft_reasoning="",
        next_timeline_id=state.next_timeline_id + 1,
    )


def _model_retry(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    item = TimelineItem(
        key=f"status-{state.next_timeline_id}",
        kind=TimelineKind.STATUS,
        title="Retrying model request",
        body=format_model_retry(event.data),
        status="running",
    )
    return replace(
        state,
        timeline=(*state.timeline, item),
        draft_text="",
        draft_reasoning="",
        next_timeline_id=state.next_timeline_id + 1,
    )


def _tool_started(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    call_id = event.data.get("call_id")
    tool_name = event.data.get("tool_name")
    if not isinstance(call_id, str) or not isinstance(tool_name, str):
        return state
    item = TimelineItem(
        key=call_id,
        kind=TimelineKind.TOOL,
        title=tool_name,
        status="running",
    )
    return replace(state, timeline=(*state.timeline, item))


def _tool_completed(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    call_id = event.data.get("call_id")
    tool_name = event.data.get("tool_name")
    if not isinstance(call_id, str) or not isinstance(tool_name, str):
        return state
    success = event.data.get("success") is True
    result = event.data.get("result")
    exit_code = None
    if tool_name == "run_command" and isinstance(result, dict):
        data = result.get("data")
        if isinstance(data, dict) and type(data.get("exit_code")) is int:
            exit_code = data["exit_code"]
            success = success and exit_code == 0
    details = json.dumps(
        {
            "exit_code": exit_code,
            "error": event.data.get("error"),
            "metadata": event.data.get("metadata", {}),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    updated = TimelineItem(
        key=call_id,
        kind=TimelineKind.TOOL,
        title=tool_name,
        status="succeeded" if success else "failed",
        details=details,
    )
    found = False
    items: list[TimelineItem] = []
    for item in state.timeline:
        if item.kind is TimelineKind.TOOL and item.key == call_id:
            items.append(replace(updated, expanded=item.expanded))
            found = True
        else:
            items.append(item)
    if not found:
        items.append(updated)
    return replace(state, timeline=tuple(items))


def _plan_updated(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    raw_items = event.data.get("items")
    if not isinstance(raw_items, list):
        return state
    items: list[PlanViewItem] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        values = (raw.get("id"), raw.get("description"), raw.get("status"), raw.get("verification"))
        if not all(isinstance(value, str) for value in values):
            continue
        item_id, description, status, verification = values
        items.append(
            PlanViewItem(
                id=item_id,
                description=description,
                status=status,
                verification=verification,
            )
        )
    return replace(state, plan=tuple(items))
