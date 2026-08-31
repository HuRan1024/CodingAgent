"""Local permission policy enforced before tool side effects."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from uuid import uuid4

from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    InteractionRequest,
    PermissionDecision,
    PermissionMode,
)
from coding_agent.models.types import ToolCall, _coerce_enum, _require_nonempty_string
from coding_agent.permissions.preview import ToolPreviewer
from coding_agent.persistence.journal import (
    PersistenceError,
    SessionEvent,
    SessionEventKind,
    SessionJournal,
)
from coding_agent.tools.base import ToolContext, ToolExecutionError, ToolResult
from coding_agent.tools.policy import WorkspacePolicy
from coding_agent.tools.shell import CommandPolicy

_READ_ONLY_TOOLS = {"list_directory", "read_file", "search_text"}
_PLAN_TOOLS = {"update_plan", "submit_plan", "ask_user"}
_CONTROL_TOOLS = _PLAN_TOOLS | {"finish_task"}
_FILE_MUTATIONS = {"write_file", "replace_text"}
_MUTATING_TOOLS = _FILE_MUTATIONS | {"run_command"}
_HARD_COMMAND = re.compile(
    r"(?:^|[\s;&|()])(?:sudo|doas|pkexec|su|shutdown|reboot|poweroff|halt|"
    r"systemctl|dd|mkfs(?:\.[a-z0-9]+)?|fdisk|parted|wipefs)(?:\s|$)"
)


class PermissionAction(StrEnum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


@dataclass(frozen=True, slots=True)
class PermissionEvaluation:
    action: PermissionAction
    reason: str | None = None
    high_risk: bool = False
    runtime_rule_allowed: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "action",
            _coerce_enum(self.action, PermissionAction, "PermissionEvaluation.action"),
        )
        if self.reason is not None:
            _require_nonempty_string(self.reason, "PermissionEvaluation.reason")
        if type(self.high_risk) is not bool:
            raise TypeError("PermissionEvaluation.high_risk must be a boolean")
        if type(self.runtime_rule_allowed) is not bool:
            raise TypeError("PermissionEvaluation.runtime_rule_allowed must be a boolean")
        if self.action is not PermissionAction.ASK and self.runtime_rule_allowed:
            raise ValueError("only approval decisions may create runtime rules")


class PermissionGate:
    def __init__(
        self,
        mode: PermissionMode,
        *,
        broker: InteractionBroker | None = None,
        journal: SessionJournal | None = None,
        previewer: ToolPreviewer | None = None,
    ) -> None:
        try:
            self._base_mode = mode if isinstance(mode, PermissionMode) else PermissionMode(mode)
        except (TypeError, ValueError) as exc:
            raise ValueError("mode must be a valid PermissionMode") from exc
        if broker is not None and not isinstance(broker, InteractionBroker):
            raise TypeError("broker must be InteractionBroker or None")
        if journal is not None and not isinstance(journal, SessionJournal):
            raise TypeError("journal must be SessionJournal or None")
        if broker is not None and journal is not None and broker.journal.path != journal.path:
            raise ValueError("broker and permission journal must match")
        self._effective_mode = self._base_mode
        self._broker = broker
        self._journal = journal if journal is not None else broker.journal if broker else None
        self._previewer = previewer or ToolPreviewer()
        self._runtime_rules: set[str] = set()

    @property
    def base_mode(self) -> PermissionMode:
        return self._base_mode

    @property
    def effective_mode(self) -> PermissionMode:
        return self._effective_mode

    @property
    def broker(self) -> InteractionBroker | None:
        return self._broker

    def begin_task(self) -> None:
        self._effective_mode = self._base_mode

    def allow_approved_plan(self) -> None:
        if self._base_mode is PermissionMode.PLAN:
            self._effective_mode = PermissionMode.ASK

    def return_to_base_mode(self) -> None:
        self._effective_mode = self._base_mode

    def end_task(self) -> None:
        self._effective_mode = self._base_mode

    def clear_runtime_rules(self) -> None:
        self._runtime_rules.clear()

    def evaluate(self, call: ToolCall, context: ToolContext) -> PermissionEvaluation:
        _validate_inputs(call, context)
        normalized_path: str | None = None
        if call.name in _FILE_MUTATIONS | _READ_ONLY_TOOLS:
            try:
                normalized_path = _normalized_path(call, context)
            except ToolExecutionError as exc:
                return PermissionEvaluation(
                    PermissionAction.DENY,
                    reason=exc.message,
                )
            if call.name in _FILE_MUTATIONS and normalized_path == ".":
                return PermissionEvaluation(
                    PermissionAction.DENY,
                    reason="workspace root cannot be a file mutation target",
                )

        if call.name == "run_command":
            command = _command(call)
            if _HARD_COMMAND.search(command.lower()) or _deletes_workspace_root(
                command,
                context,
            ):
                return PermissionEvaluation(
                    PermissionAction.DENY,
                    reason="command crosses a non-approvable safety boundary",
                )

        if self._effective_mode is PermissionMode.PLAN:
            if call.name in _READ_ONLY_TOOLS | _PLAN_TOOLS:
                return PermissionEvaluation(PermissionAction.ALLOW)
            return PermissionEvaluation(
                PermissionAction.DENY,
                reason="plan mode allows only read, planning, and interaction tools",
            )

        if call.name in _FILE_MUTATIONS and _is_sensitive_path(normalized_path or ""):
            return PermissionEvaluation(
                PermissionAction.ASK,
                reason="sensitive files require one-time approval",
            )

        if call.name == "run_command":
            command_decision = CommandPolicy().check(_command(call))
            if command_decision is not None:
                return PermissionEvaluation(
                    PermissionAction.ASK,
                    reason=command_decision.reason,
                    high_risk=True,
                )

        if self._effective_mode is PermissionMode.ACCEPT_EDITS and call.name in _FILE_MUTATIONS:
            return PermissionEvaluation(PermissionAction.ALLOW)

        rule_key = _runtime_rule_key(call, context)
        if rule_key in self._runtime_rules:
            return PermissionEvaluation(PermissionAction.ALLOW)

        if call.name in _READ_ONLY_TOOLS | _CONTROL_TOOLS:
            return PermissionEvaluation(PermissionAction.ALLOW)
        if call.name in _MUTATING_TOOLS:
            return PermissionEvaluation(
                PermissionAction.ASK,
                runtime_rule_allowed=True,
            )
        return PermissionEvaluation(
            PermissionAction.ASK,
            reason="unclassified tools require approval",
            runtime_rule_allowed=True,
        )

    def remember_for_run(
        self,
        call: ToolCall,
        context: ToolContext,
        evaluation: PermissionEvaluation,
    ) -> None:
        _validate_inputs(call, context)
        if not isinstance(evaluation, PermissionEvaluation):
            raise TypeError("evaluation must be PermissionEvaluation")
        if evaluation.action is not PermissionAction.ASK or not evaluation.runtime_rule_allowed:
            raise ValueError("this permission cannot create a runtime rule")
        self._runtime_rules.add(_runtime_rule_key(call, context))

    def authorize(self, call: ToolCall, context: ToolContext) -> None:
        evaluation = self.evaluate(call, context)
        if evaluation.action is PermissionAction.DENY:
            raise ToolExecutionError(
                "permission_denied",
                evaluation.reason or "tool call was denied by local policy",
            )
        if evaluation.action is PermissionAction.ASK:
            self._request_approval(call, context, evaluation)
        elif call.name in _MUTATING_TOOLS:
            self._persist_automatic_allow()
        if call.name in _MUTATING_TOOLS:
            self._persist_before_execution(
                SessionEventKind.TOOL_CALL_INTENT,
                {"call": call.to_dict()},
            )

    def record_result(self, call: ToolCall, result: ToolResult) -> None:
        if not isinstance(call, ToolCall):
            raise TypeError("call must be ToolCall")
        if not isinstance(result, ToolResult):
            raise TypeError("result must be ToolResult")
        if call.name not in _MUTATING_TOOLS or self._journal is None:
            return
        try:
            self._append_event(
                SessionEventKind.TOOL_RESULT,
                {"result": result.to_dict()},
            )
        except PersistenceError as exc:
            raise ToolExecutionError(
                "persistence_ambiguous",
                "The tool finished and may have changed the workspace, but its result could "
                "not be saved. It will not be retried automatically.",
            ) from exc

    def _request_approval(
        self,
        call: ToolCall,
        context: ToolContext,
        evaluation: PermissionEvaluation,
    ) -> None:
        if self._broker is None:
            raise ToolExecutionError(
                "approval_required",
                evaluation.reason or "tool call requires user approval",
            )
        preview = self._previewer.preview(
            call,
            context,
            reason=evaluation.reason,
        )
        options = [PermissionDecision.ALLOW_ONCE.value]
        if evaluation.runtime_rule_allowed:
            options.append(PermissionDecision.ALLOW_FOR_RUN.value)
        options.extend([PermissionDecision.DENY.value, "cancel"])
        request = InteractionRequest.new(
            session_id=self._broker.session_id,
            kind=InteractionKind.PERMISSION,
            body=preview.render(),
            options=options,
        )
        decision = self._broker.request(request)
        if decision.choice == "cancel":
            raise ToolExecutionError(
                "interaction_cancelled",
                "permission interaction was cancelled",
            )
        if decision.choice == PermissionDecision.DENY.value:
            raise ToolExecutionError(
                "permission_denied",
                "tool call was denied by the user",
            )
        if not preview.is_current(call, context):
            raise ToolExecutionError(
                "stale_preview",
                "approved file preview is stale; request approval again",
            )
        if decision.choice == PermissionDecision.ALLOW_FOR_RUN.value:
            self.remember_for_run(call, context, evaluation)

    def _persist_automatic_allow(self) -> None:
        decision = InteractionDecision(
            request_id=str(uuid4()),
            choice=PermissionDecision.ALLOW_ONCE.value,
        )
        self._persist_before_execution(
            SessionEventKind.PERMISSION_DECISION,
            {"decision": decision.to_dict()},
        )

    def _persist_before_execution(self, kind: SessionEventKind, data: dict) -> None:
        if self._journal is None:
            return
        try:
            self._append_event(kind, data)
        except PersistenceError as exc:
            raise ToolExecutionError(
                "persistence_error",
                "required tool authorization facts could not be persisted",
            ) from exc

    def _append_event(self, kind: SessionEventKind, data: dict) -> None:
        assert self._journal is not None
        self._journal.append(
            SessionEvent(
                sequence=self._journal.next_sequence,
                kind=kind,
                data=data,
            )
        )


def _validate_inputs(call: ToolCall, context: ToolContext) -> None:
    if not isinstance(call, ToolCall):
        raise TypeError("call must be ToolCall")
    if not isinstance(context, ToolContext):
        raise TypeError("context must be ToolContext")


def _normalized_path(call: ToolCall, context: ToolContext) -> str:
    raw = call.arguments.get("path", ".")
    if not isinstance(raw, str):
        raise ToolExecutionError("workspace_violation", "workspace path must be a string")
    resolved = WorkspacePolicy(context.workspace_root).resolve(raw)
    relative = resolved.relative_to(context.workspace_root)
    return relative.as_posix() or "."


def _command(call: ToolCall) -> str:
    return _require_nonempty_string(call.arguments.get("command"), "run_command.command")


def _runtime_rule_key(call: ToolCall, context: ToolContext) -> str:
    if call.name in _FILE_MUTATIONS | _READ_ONLY_TOOLS:
        target = _normalized_path(call, context)
    elif call.name == "run_command":
        target = " ".join(_command(call).split())
    else:
        target = json.dumps(
            call.arguments,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    return json.dumps(
        {
            "tool": call.name,
            "target": target,
            "cwd": str(context.workspace_root),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _is_sensitive_path(path: str) -> bool:
    parts = [part.lower() for part in PurePosixPath(path).parts]
    if not parts:
        return False
    name = parts[-1]
    return (
        name == ".env"
        or name.startswith(".env.")
        or name in {"id_rsa", "id_ed25519", "credentials", "credentials.json"}
        or name.endswith((".pem", ".key"))
        or any(part in {".ssh", "secrets"} for part in parts[:-1])
    )


def _deletes_workspace_root(command: str, context: ToolContext) -> bool:
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return False
    separators = {";", "&&", "||", "|", "&"}
    workspace_targets = {
        ".",
        "./",
        str(context.workspace_root),
        context.workspace_root.as_posix(),
    }
    start = 0
    for index in range(len(tokens) + 1):
        if index < len(tokens) and tokens[index] not in separators:
            continue
        segment = tokens[start:index]
        start = index + 1
        if not segment or segment[0] != "rm":
            continue
        flags = [token for token in segment[1:] if token.startswith("-")]
        recursive = any("r" in flag[1:] or flag == "--recursive" for flag in flags)
        force = any("f" in flag[1:] or flag == "--force" for flag in flags)
        targets = [token for token in segment[1:] if not token.startswith("-")]
        if recursive and force and any(target in workspace_targets for target in targets):
            return True
    return False
