"""Decision-focused tool previews with private stale-approval bindings."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from coding_agent.models.types import JsonValue, ToolCall, _require_nonempty_string
from coding_agent.tools.base import ToolContext
from coding_agent.tools.policy import WorkspacePolicy

_FILE_TOOLS = {"write_file", "replace_text"}


@dataclass(frozen=True, slots=True)
class ToolPreview:
    summary: str
    target: str
    reason: str | None
    _call_digest: str
    _source_digest: str | None

    def __post_init__(self) -> None:
        _require_nonempty_string(self.summary, "ToolPreview.summary")
        _require_nonempty_string(self.target, "ToolPreview.target")
        if self.reason is not None:
            _require_nonempty_string(self.reason, "ToolPreview.reason")
        _require_nonempty_string(self._call_digest, "ToolPreview._call_digest")
        if self._source_digest is not None:
            _require_nonempty_string(
                self._source_digest,
                "ToolPreview._source_digest",
            )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "summary": self.summary,
            "target": self.target,
            "reason": self.reason,
        }

    def render(self) -> str:
        lines = [self.summary, self.target]
        if self.reason is not None:
            lines.append(self.reason)
        return "\n".join(lines)

    def is_current(self, call: ToolCall, context: ToolContext) -> bool:
        if not isinstance(call, ToolCall):
            raise TypeError("call must be ToolCall")
        if not isinstance(context, ToolContext):
            raise TypeError("context must be ToolContext")
        if self._call_digest != _call_digest(call):
            return False
        if call.name not in _FILE_TOOLS:
            return True
        return self._source_digest == _source_digest(call, context)


class ToolPreviewer:
    def preview(
        self,
        call: ToolCall,
        context: ToolContext,
        *,
        reason: str | None = None,
    ) -> ToolPreview:
        if not isinstance(call, ToolCall):
            raise TypeError("call must be ToolCall")
        if not isinstance(context, ToolContext):
            raise TypeError("context must be ToolContext")
        summary, target = _public_preview(call)
        return ToolPreview(
            summary=summary,
            target=target,
            reason=reason,
            _call_digest=_call_digest(call),
            _source_digest=(_source_digest(call, context) if call.name in _FILE_TOOLS else None),
        )


def _public_preview(call: ToolCall) -> tuple[str, str]:
    if call.name == "write_file":
        target = _path_argument(call)
        summary = (
            "Overwrite workspace file"
            if call.arguments.get("overwrite") is True
            else "Create workspace file"
        )
        return summary, target
    if call.name == "replace_text":
        return "Replace text in workspace file", _path_argument(call)
    if call.name == "run_command":
        command = call.arguments.get("command")
        return "Run Bash command", _require_nonempty_string(command, "command")
    if call.name == "read_file":
        return "Read workspace file", _path_argument(call)
    if call.name == "list_directory":
        return "List workspace directory", str(call.arguments.get("path", "."))
    if call.name == "search_text":
        return "Search workspace text", str(call.arguments.get("path", "."))
    return (
        f"Use {call.name}",
        json.dumps(call.arguments, ensure_ascii=False, sort_keys=True),
    )


def _path_argument(call: ToolCall) -> str:
    return _require_nonempty_string(call.arguments.get("path"), f"{call.name}.path")


def _call_digest(call: ToolCall) -> str:
    canonical = json.dumps(
        {"tool": call.name, "arguments": call.arguments},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _source_digest(call: ToolCall, context: ToolContext) -> str:
    path = WorkspacePolicy(context.workspace_root).resolve(_path_argument(call))
    if not path.exists():
        return "missing"
    if not path.is_file():
        return "not-a-file"
    try:
        content = path.read_bytes()
    except OSError:
        return "unreadable"
    return hashlib.sha256(content).hexdigest()
