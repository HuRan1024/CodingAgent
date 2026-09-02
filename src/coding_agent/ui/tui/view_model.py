"""Pure Textual-independent state reduction for the interactive workbench."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType

from coding_agent.interaction.types import InteractionRequest
from coding_agent.models.streaming import ModelStreamEventKind
from coding_agent.models.types import JsonValue, MessageRole
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.presentation import (
    format_interaction_prompt,
    format_model_retry,
    format_tool_call_invocation,
    format_tool_call_summary,
)
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolResult

_CONTROL_TOOLS = frozenset({"update_plan", "submit_plan", "ask_user", "finish_task"})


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
class ToolActivityItem:
    call_id: str
    tool_name: str
    summary: str
    invocation: str = ""
    status: str = "running"
    details: str = ""


@dataclass(frozen=True, slots=True)
class ToolActivityGroup:
    key: str
    items: tuple[ToolActivityItem, ...]
    expanded: bool = False

    @property
    def kind(self) -> TimelineKind:
        return TimelineKind.TOOL

    @property
    def status(self) -> str:
        statuses = {item.status for item in self.items}
        if "running" in statuses:
            return "running"
        if "failed" in statuses:
            return "failed"
        return "succeeded"

    @property
    def title(self) -> str:
        counts = Counter(item.tool_name for item in self.items)
        labels = {
            "list_directory": ("查看", "个目录"),
            "read_file": ("读取", "个文件"),
            "search_text": ("搜索", "次"),
            "write_file": ("写入", "个文件"),
            "replace_text": ("修改", "个文件"),
            "run_command": ("运行", "条命令"),
        }
        parts: list[str] = []
        for tool_name, count in counts.items():
            verb, unit = labels.get(tool_name, ("调用", f" 次 {tool_name}"))
            parts.append(f"{verb} {count} {unit}")
        prefix = "正在执行" if self.status == "running" else "已完成"
        return f"{prefix} · " + " · ".join(parts)

    @property
    def details(self) -> str:
        icons = {"running": "◌", "succeeded": "✓", "failed": "×"}
        lines: list[str] = []
        for item in self.items:
            line = f"{icons.get(item.status, '·')} {item.summary}"
            if item.details:
                line += f" · {item.details}"
            if item.invocation:
                line += f"\n  {item.invocation.replace(chr(10), chr(10) + '  ')}"
            lines.append(line)
        return "\n".join(lines)


TimelineEntry = TimelineItem | ToolActivityGroup


@dataclass(frozen=True, slots=True)
class PlanViewItem:
    id: str
    description: str
    status: str
    verification: str


@dataclass(frozen=True, slots=True)
class WorkbenchState:
    timeline: tuple[TimelineEntry, ...] = ()
    draft_text: str = ""
    draft_reasoning: str = ""
    plan: tuple[PlanViewItem, ...] = ()
    context: Mapping[str, JsonValue] = field(default_factory=lambda: MappingProxyType({}))
    pending_interaction: InteractionRequest | None = None
    task_running: bool = False
    task_status: str = "idle"
    active_tool_group_key: str | None = None
    next_timeline_id: int = 1


def workbench_from_session(session: SessionState) -> WorkbenchState:
    if not isinstance(session, SessionState):
        raise TypeError("session must be SessionState")
    state = WorkbenchState(
        plan=tuple(
            PlanViewItem(
                id=item.id,
                description=item.description,
                status=item.status.value,
                verification=item.verification,
            )
            for item in session.current_plan
        ),
        context=MappingProxyType(dict(session.context_statistics)),
        task_status=session.phase.value,
    )
    for message in session.messages:
        if message.role is MessageRole.USER and message.content:
            state = append_user_message(state, message.content)
            continue
        if message.role is MessageRole.ASSISTANT:
            if message.content or message.reasoning_content:
                state = _append_assistant_message(
                    state,
                    message.content or "",
                    message.reasoning_content or "",
                )
            if message.tool_calls:
                state = replace(state, active_tool_group_key=None)
                for call in message.tool_calls:
                    state = _tool_started_values(
                        state,
                        call_id=call.id,
                        tool_name=call.name,
                        summary=format_tool_call_summary(call.name, call.arguments),
                        invocation=format_tool_call_invocation(call.name, call.arguments),
                        interaction_prompt=format_interaction_prompt(
                            call.name,
                            call.arguments,
                        ),
                    )
            continue
        if message.role is MessageRole.TOOL and message.content:
            try:
                result = ToolResult.from_dict(json.loads(message.content))
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
            state = _tool_completed_values(
                state,
                call_id=result.call_id,
                tool_name=result.tool_name,
                success=result.success,
                error=None if result.error is None else result.error.to_dict(),
                metadata=result.metadata,
                result=result.to_dict(),
            )
    return replace(state, active_tool_group_key=None, task_running=False)


def append_user_message(state: WorkbenchState, message: str) -> WorkbenchState:
    if not isinstance(state, WorkbenchState):
        raise TypeError("state must be WorkbenchState")
    if not isinstance(message, str) or not message.strip():
        raise ValueError("message must be a non-empty string")
    item = TimelineItem(
        key=f"user-{state.next_timeline_id}",
        kind=TimelineKind.USER,
        title="你",
        body=message.strip(),
        status="complete",
    )
    return replace(
        state,
        timeline=(*state.timeline, item),
        active_tool_group_key=None,
        next_timeline_id=state.next_timeline_id + 1,
    )


def reduce_event(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    if not isinstance(state, WorkbenchState):
        raise TypeError("state must be WorkbenchState")
    if not isinstance(event, AgentEvent):
        raise TypeError("event must be AgentEvent")

    if event.kind is EventKind.TASK_STARTED:
        return replace(
            state,
            task_running=True,
            task_status="running",
            active_tool_group_key=None,
        )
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
            active_tool_group_key=None,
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
    entries: list[TimelineEntry] = []
    for entry in state.timeline:
        if isinstance(entry, ToolActivityGroup) and (
            entry.key == call_id or any(item.call_id == call_id for item in entry.items)
        ):
            entries.append(replace(entry, expanded=not entry.expanded))
        else:
            entries.append(entry)
    return replace(state, timeline=tuple(entries))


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


def _append_assistant_message(
    state: WorkbenchState,
    body: str,
    reasoning: str,
) -> WorkbenchState:
    item = TimelineItem(
        key=f"assistant-{state.next_timeline_id}",
        kind=TimelineKind.ASSISTANT,
        title="助手",
        body=body,
        reasoning=reasoning,
        status="complete",
    )
    return replace(
        state,
        timeline=(*state.timeline, item),
        active_tool_group_key=None,
        next_timeline_id=state.next_timeline_id + 1,
    )


def _finalize_draft(state: WorkbenchState) -> WorkbenchState:
    if not state.draft_text and not state.draft_reasoning:
        return state
    appended = _append_assistant_message(state, state.draft_text, state.draft_reasoning)
    return replace(appended, draft_text="", draft_reasoning="")


def _model_completed(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    finalized = replace(_finalize_draft(state), active_tool_group_key=None)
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
        title="模型错误",
        body=f"模型请求失败（{safe_type}）。",
        status="failed",
    )
    return replace(
        state,
        timeline=(*state.timeline, item),
        draft_text="",
        draft_reasoning="",
        active_tool_group_key=None,
        next_timeline_id=state.next_timeline_id + 1,
    )


def _model_retry(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    item = TimelineItem(
        key=f"status-{state.next_timeline_id}",
        kind=TimelineKind.STATUS,
        title="正在重试模型请求",
        body=format_model_retry(event.data),
        status="running",
    )
    return replace(
        state,
        timeline=(*state.timeline, item),
        draft_text="",
        draft_reasoning="",
        active_tool_group_key=None,
        next_timeline_id=state.next_timeline_id + 1,
    )


def _tool_started(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    call_id = event.data.get("call_id")
    tool_name = event.data.get("tool_name")
    summary = event.data.get("summary")
    invocation = event.data.get("invocation")
    interaction_prompt = event.data.get("interaction_prompt")
    if not isinstance(call_id, str) or not isinstance(tool_name, str):
        return state
    return _tool_started_values(
        state,
        call_id=call_id,
        tool_name=tool_name,
        summary=summary if isinstance(summary, str) and summary else tool_name,
        invocation=invocation if isinstance(invocation, str) else "",
        interaction_prompt=(interaction_prompt if isinstance(interaction_prompt, str) else ""),
    )


def _tool_started_values(
    state: WorkbenchState,
    *,
    call_id: str,
    tool_name: str,
    summary: str,
    invocation: str = "",
    interaction_prompt: str = "",
) -> WorkbenchState:
    if tool_name == "ask_user":
        return _append_interaction_prompt(state, interaction_prompt)
    if tool_name in _CONTROL_TOOLS:
        return state
    activity = ToolActivityItem(
        call_id=call_id,
        tool_name=tool_name,
        summary=summary,
        invocation=invocation,
    )
    if state.active_tool_group_key is not None:
        entries: list[TimelineEntry] = []
        found = False
        for entry in state.timeline:
            if isinstance(entry, ToolActivityGroup) and entry.key == state.active_tool_group_key:
                entries.append(replace(entry, items=(*entry.items, activity)))
                found = True
            else:
                entries.append(entry)
        if found:
            return replace(state, timeline=tuple(entries))
    key = f"activity-{state.next_timeline_id}"
    group = ToolActivityGroup(key=key, items=(activity,))
    return replace(
        state,
        timeline=(*state.timeline, group),
        active_tool_group_key=key,
        next_timeline_id=state.next_timeline_id + 1,
    )


def _append_interaction_prompt(state: WorkbenchState, prompt: str) -> WorkbenchState:
    normalized = prompt.strip()
    if not normalized:
        return state
    if state.timeline and isinstance(state.timeline[-1], TimelineItem):
        latest = state.timeline[-1]
        if latest.kind is TimelineKind.ASSISTANT:
            if normalized in latest.body:
                return state
            body = latest.body.rstrip()
            body = f"{body}\n\n{normalized}" if body else normalized
            return replace(
                state,
                timeline=(*state.timeline[:-1], replace(latest, body=body)),
            )
    return _append_assistant_message(state, normalized, "")


def _tool_completed(state: WorkbenchState, event: AgentEvent) -> WorkbenchState:
    call_id = event.data.get("call_id")
    tool_name = event.data.get("tool_name")
    if not isinstance(call_id, str) or not isinstance(tool_name, str):
        return state
    return _tool_completed_values(
        state,
        call_id=call_id,
        tool_name=tool_name,
        success=event.data.get("success") is True,
        error=event.data.get("error"),
        metadata=event.data.get("metadata"),
        result=event.data.get("result"),
    )


def _tool_completed_values(
    state: WorkbenchState,
    *,
    call_id: str,
    tool_name: str,
    success: bool,
    error: object,
    metadata: object,
    result: object,
) -> WorkbenchState:
    if tool_name == "finish_task":
        return _append_finish_report(state, result) if success else state
    if tool_name in _CONTROL_TOOLS:
        return state
    result_mapping = result if isinstance(result, dict) else {}
    exit_code: int | None = None
    data = result_mapping.get("data")
    if tool_name == "run_command" and isinstance(data, dict):
        raw_exit_code = data.get("exit_code")
        if type(raw_exit_code) is int:
            exit_code = raw_exit_code
            success = success and exit_code == 0
    detail = _tool_detail(
        exit_code=exit_code,
        metadata=metadata if isinstance(metadata, dict) else {},
        result_metadata=(
            result_mapping.get("metadata")
            if isinstance(result_mapping.get("metadata"), dict)
            else {}
        ),
        error=error,
    )
    entries: list[TimelineEntry] = []
    found = False
    for entry in state.timeline:
        if not isinstance(entry, ToolActivityGroup):
            entries.append(entry)
            continue
        items: list[ToolActivityItem] = []
        changed = False
        for item in entry.items:
            if item.call_id == call_id:
                items.append(
                    replace(
                        item,
                        status="succeeded" if success else "failed",
                        details=detail,
                    )
                )
                changed = True
                found = True
            else:
                items.append(item)
        entries.append(replace(entry, items=tuple(items)) if changed else entry)
    if found:
        return replace(state, timeline=tuple(entries))
    started = _tool_started_values(
        state,
        call_id=call_id,
        tool_name=tool_name,
        summary=tool_name,
    )
    return _tool_completed_values(
        started,
        call_id=call_id,
        tool_name=tool_name,
        success=success,
        error=error,
        metadata=metadata,
        result=result,
    )


def _append_finish_report(state: WorkbenchState, result: object) -> WorkbenchState:
    report = _finish_report_from_result(result)
    if not report:
        return state
    if state.timeline and isinstance(state.timeline[-1], TimelineItem):
        latest = state.timeline[-1]
        if latest.kind is TimelineKind.ASSISTANT:
            if report in latest.body:
                return state
            body = latest.body.rstrip()
            body = f"{body}\n\n{report}" if body else report
            return replace(
                state,
                timeline=(*state.timeline[:-1], replace(latest, body=body)),
            )
    return _append_assistant_message(state, report, "")


def _finish_report_from_result(result: object) -> str:
    result_mapping = result if isinstance(result, dict) else {}
    data = result_mapping.get("data")
    if not isinstance(data, dict):
        return ""
    summary = data.get("summary")
    verification = data.get("verification")
    limitations = data.get("limitations")
    if not isinstance(summary, str) or not summary.strip():
        return ""
    if not isinstance(verification, str) or not verification.strip():
        return ""
    lines = [summary.strip(), "", f"验证：{verification.strip()}"]
    if isinstance(limitations, str) and limitations.strip():
        lines.append(f"限制：{limitations.strip()}")
    return "\n".join(lines)


def _tool_detail(
    *,
    exit_code: int | None,
    metadata: Mapping[str, object],
    result_metadata: Mapping[str, object],
    error: object,
) -> str:
    merged = dict(result_metadata)
    merged.update(metadata)
    parts: list[str] = []
    if exit_code is not None:
        parts.append(f"exit {exit_code}")
    duration = merged.get("duration_ms")
    if type(duration) is int and duration >= 0:
        parts.append(f"{duration}ms")
    if merged.get("timed_out") is True:
        parts.append("已超时")
    if merged.get("cancelled") is True:
        parts.append("已取消")
    if merged.get("truncated") is True or merged.get("partial_output") is True:
        parts.append("输出已截断")
    if isinstance(error, dict):
        message = error.get("message")
        error_type = error.get("type")
        safe_error = message if isinstance(message, str) and message else error_type
        if isinstance(safe_error, str) and safe_error:
            normalized = " ".join(safe_error.split())
            parts.append(normalized if len(normalized) <= 100 else f"{normalized[:97]}...")
    return " · ".join(parts)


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
