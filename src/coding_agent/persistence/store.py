"""Project-isolated session metadata, atomic snapshots, and recovery."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import StrEnum
from os import PathLike
from pathlib import Path
from uuid import UUID, uuid4

from coding_agent.interaction.types import InteractionDecision, InteractionRequest
from coding_agent.models.types import JsonValue, Message, MessageRole, PlanItem
from coding_agent.persistence.journal import (
    JournalCorruptionError,
    PersistenceError,
    SessionEvent,
    SessionEventKind,
    SessionJournal,
)
from coding_agent.persistence.paths import (
    canonical_workspace_root,
    project_id_for,
    resolve_state_root,
)
from coding_agent.persistence.types import (
    ProjectMetadata,
    SessionMetadata,
    WorkspaceBinding,
    require_session_project,
)
from coding_agent.session import ActiveTaskCheckpoint, SessionState
from coding_agent.tools.base import ToolResult

_TITLE_LIMIT = 80


class SnapshotWriteError(PersistenceError):
    """Raised when an atomic session snapshot cannot be replaced."""


class SessionNotFoundError(PersistenceError):
    """Raised when a requested session does not exist in this project."""


class SessionRecoveryStatus(StrEnum):
    READY = "ready"
    INTERRUPTED = "interrupted"


@dataclass(slots=True)
class SessionRecovery:
    metadata: SessionMetadata
    state: SessionState
    status: SessionRecoveryStatus
    last_sequence: int
    pending_interaction: InteractionRequest | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.metadata, SessionMetadata):
            raise TypeError("SessionRecovery.metadata must be SessionMetadata")
        if not isinstance(self.state, SessionState):
            raise TypeError("SessionRecovery.state must be SessionState")
        if self.metadata.session_id != self.state.session_id:
            raise ValueError("SessionRecovery metadata and state session IDs must match")
        try:
            self.status = (
                self.status
                if isinstance(self.status, SessionRecoveryStatus)
                else SessionRecoveryStatus(self.status)
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("SessionRecovery.status is invalid") from exc
        if type(self.last_sequence) is not int:
            raise TypeError("SessionRecovery.last_sequence must be an integer")
        if self.last_sequence < 0:
            raise ValueError("SessionRecovery.last_sequence must be non-negative")
        if self.pending_interaction is not None:
            if not isinstance(self.pending_interaction, InteractionRequest):
                raise TypeError(
                    "SessionRecovery.pending_interaction must be InteractionRequest or None"
                )
            if self.pending_interaction.session_id != self.state.session_id:
                raise ValueError("pending interaction must belong to the recovered session")


class SessionStore:
    def __init__(
        self,
        workspace_root: str | PathLike[str],
        *,
        state_root: str | PathLike[str] | None = None,
    ) -> None:
        self.workspace_root = canonical_workspace_root(workspace_root)
        self.state_root = resolve_state_root(state_root)
        self.project_id = project_id_for(self.workspace_root)
        self.project_directory = self.state_root / "projects" / self.project_id
        self.project_file = self.project_directory / "project.json"
        self.sessions_directory = self.project_directory / "sessions"
        self._workspace_binding = WorkspaceBinding(
            kind="shared",
            root=str(self.workspace_root),
        )
        self._initialize_project()

    def create(self, *, title: str | None = None) -> SessionRecovery:
        metadata = SessionMetadata.new(
            project_id=self.project_id,
            workspace=self._workspace_binding,
            title=title,
        )
        directory = self.session_directory(metadata.session_id)
        try:
            directory.mkdir(parents=False, exist_ok=False)
            (directory / "checkpoints").mkdir()
            _atomic_write_json(
                directory / "metadata.json",
                metadata.to_dict(),
                error_message="failed to write session metadata",
            )
            SessionJournal.create(directory / "events.jsonl")
            state = SessionState.new(
                self.workspace_root,
                session_id=metadata.session_id,
            )
            self._write_snapshot(state, sequence=0, pending_interaction=None)
        except (OSError, PersistenceError):
            _remove_new_session_directory(directory)
            raise
        return SessionRecovery(
            metadata=metadata,
            state=state,
            status=SessionRecoveryStatus.READY,
            last_sequence=0,
        )

    def list(self, *, include_archived: bool = False) -> list[SessionMetadata]:
        records: list[tuple[int, str, SessionMetadata]] = []
        for directory in self.sessions_directory.iterdir():
            if not directory.is_dir():
                continue
            metadata_path = directory / "metadata.json"
            if not metadata_path.is_file():
                continue
            metadata = self._read_metadata(directory.name)
            if metadata.archived and not include_archived:
                continue
            snapshot_path = directory / "snapshot.json"
            modified = snapshot_path.stat().st_mtime_ns if snapshot_path.exists() else 0
            records.append((modified, metadata.session_id, metadata))
        records.sort(key=lambda item: (-item[0], item[1]))
        return [SessionMetadata.from_dict(metadata.to_dict()) for _, _, metadata in records]

    def resume(self, session_id: str) -> SessionRecovery:
        metadata = self._read_metadata(session_id)
        require_session_project(metadata, self.project_id)
        if metadata.workspace.to_dict() != self._workspace_binding.to_dict():
            raise ValueError("session workspace binding does not match current project")
        snapshot = self._read_snapshot(session_id)
        state = snapshot["state"]
        self._validate_state(state)
        pending = snapshot["pending_interaction"]
        snapshot_sequence = snapshot["sequence"]
        journal_events = self.journal(session_id).read_valid()
        if snapshot_sequence > len(journal_events):
            raise JournalCorruptionError("snapshot sequence exceeds journal sequence")
        for event in journal_events[snapshot_sequence:]:
            pending = _replay_event(state, pending, event)
        status = (
            SessionRecoveryStatus.INTERRUPTED
            if state.active_task_start_index is not None
            else SessionRecoveryStatus.READY
        )
        return SessionRecovery(
            metadata=metadata,
            state=state,
            status=status,
            last_sequence=len(journal_events),
            pending_interaction=pending,
        )

    def rename(self, session_id: str, title: str) -> SessionMetadata:
        metadata = self._read_metadata(session_id)
        updated = SessionMetadata(
            session_id=metadata.session_id,
            project_id=metadata.project_id,
            workspace=metadata.workspace,
            title=title,
            archived=metadata.archived,
        )
        self._write_metadata(updated)
        return SessionMetadata.from_dict(updated.to_dict())

    def archive(self, session_id: str) -> SessionMetadata:
        metadata = self._read_metadata(session_id)
        updated = SessionMetadata(
            session_id=metadata.session_id,
            project_id=metadata.project_id,
            workspace=metadata.workspace,
            title=metadata.title,
            archived=True,
        )
        self._write_metadata(updated)
        return SessionMetadata.from_dict(updated.to_dict())

    def ensure_title(self, session_id: str, task: str) -> SessionMetadata:
        metadata = self._read_metadata(session_id)
        if metadata.title is not None:
            return metadata
        title = _title_for_task(task)
        return self.rename(session_id, title)

    def snapshot(
        self,
        state: SessionState,
        *,
        pending_interaction: InteractionRequest | None = None,
    ) -> None:
        metadata = self._validate_state(state)
        if metadata.title is None:
            first_task = next(
                (
                    message.content
                    for message in state.messages
                    if message.role is MessageRole.USER and (message.content or "").strip()
                ),
                None,
            )
            if first_task is not None:
                self.rename(state.session_id, _title_for_task(first_task))
        if pending_interaction is not None and pending_interaction.session_id != state.session_id:
            raise ValueError("pending interaction must belong to snapshot session")
        sequence = len(self.journal(state.session_id).read_valid())
        self._write_snapshot(
            state,
            sequence=sequence,
            pending_interaction=pending_interaction,
        )

    def append_event(
        self,
        session_id: str,
        kind: SessionEventKind,
        data: dict[str, JsonValue],
    ) -> SessionEvent:
        self._read_metadata(session_id)
        journal = self.journal(session_id)
        event = SessionEvent(
            sequence=journal.next_sequence,
            kind=kind,
            data=data,
        )
        if event.kind is SessionEventKind.INTERACTION_REQUEST:
            request = InteractionRequest.from_dict(event.data["request"])
            if request.session_id != session_id:
                raise ValueError("interaction request must belong to journal session")
        return journal.append(event)

    def clear_context(self, state: SessionState) -> None:
        self._validate_state(state)
        self.append_event(
            state.session_id,
            SessionEventKind.CONTEXT_BOUNDARY,
            {"reason": "user_clear"},
        )
        state.clear_context()
        self.snapshot(state)

    def compact_completed_context(self, state: SessionState) -> bool:
        self._validate_state(state)
        if state.active_task_start_index is not None or not state.messages:
            return False
        self.append_event(
            state.session_id,
            SessionEventKind.CONTEXT_BOUNDARY,
            {"reason": "user_compact"},
        )
        state.compact_completed_context()
        self.snapshot(state)
        return True

    def journal(self, session_id: str) -> SessionJournal:
        directory = self.session_directory(session_id)
        if not directory.is_dir():
            raise SessionNotFoundError("session does not exist in current project")
        return SessionJournal(directory / "events.jsonl")

    def session_directory(self, session_id: str) -> Path:
        return self.sessions_directory / _require_session_id(session_id)

    def _initialize_project(self) -> None:
        self.sessions_directory.mkdir(parents=True, exist_ok=True)
        expected = ProjectMetadata(
            project_id=self.project_id,
            workspace=self._workspace_binding,
        )
        if self.project_file.exists():
            value = _read_json(self.project_file, "project metadata")
            actual = ProjectMetadata.from_dict(value)
            if actual.to_dict() != expected.to_dict():
                raise ValueError("project metadata does not match current workspace")
            return
        _atomic_write_json(
            self.project_file,
            expected.to_dict(),
            error_message="failed to write project metadata",
        )

    def _validate_state(self, state: SessionState) -> SessionMetadata:
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")
        metadata = self._read_metadata(state.session_id)
        require_session_project(metadata, self.project_id)
        if canonical_workspace_root(state.workspace_root) != self.workspace_root:
            raise ValueError("session state workspace does not match current project")
        return metadata

    def _read_metadata(self, session_id: str) -> SessionMetadata:
        path = self.session_directory(session_id) / "metadata.json"
        if not path.is_file():
            raise SessionNotFoundError("session does not exist in current project")
        metadata = SessionMetadata.from_dict(_read_json(path, "session metadata"))
        if metadata.session_id != session_id:
            raise ValueError("session metadata ID does not match its directory")
        return metadata

    def _write_metadata(self, metadata: SessionMetadata) -> None:
        require_session_project(metadata, self.project_id)
        _atomic_write_json(
            self.session_directory(metadata.session_id) / "metadata.json",
            metadata.to_dict(),
            error_message="failed to write session metadata",
        )

    def _read_snapshot(
        self,
        session_id: str,
    ) -> dict[str, int | SessionState | InteractionRequest | None]:
        path = self.session_directory(session_id) / "snapshot.json"
        value = _read_json(path, "session snapshot")
        if not isinstance(value, dict) or set(value) != {
            "sequence",
            "state",
            "pending_interaction",
        }:
            raise TypeError("session snapshot has invalid fields")
        sequence = value["sequence"]
        if type(sequence) is not int:
            raise TypeError("session snapshot sequence must be an integer")
        if sequence < 0:
            raise ValueError("session snapshot sequence must be non-negative")
        state = SessionState.from_dict(value["state"])
        pending_value = value["pending_interaction"]
        pending = None if pending_value is None else InteractionRequest.from_dict(pending_value)
        if state.session_id != session_id:
            raise ValueError("session snapshot ID does not match its directory")
        return {
            "sequence": sequence,
            "state": state,
            "pending_interaction": pending,
        }

    def _write_snapshot(
        self,
        state: SessionState,
        *,
        sequence: int,
        pending_interaction: InteractionRequest | None,
    ) -> None:
        path = self.session_directory(state.session_id) / "snapshot.json"
        payload: dict[str, JsonValue] = {
            "sequence": sequence,
            "state": state.to_dict(),
            "pending_interaction": (
                None if pending_interaction is None else pending_interaction.to_dict()
            ),
        }
        try:
            _atomic_write_json(
                path,
                payload,
                error_message="failed to write session snapshot",
            )
        except PersistenceError as exc:
            raise SnapshotWriteError("failed to write session snapshot") from exc


def _replay_event(
    state: SessionState,
    pending: InteractionRequest | None,
    event: SessionEvent,
) -> InteractionRequest | None:
    if event.kind is SessionEventKind.USER_MESSAGE:
        if state.active_task_start_index is None:
            state.active_task_start_index = len(state.messages)
        state.messages.append(Message.from_dict(event.data["message"]))
    elif event.kind is SessionEventKind.ASSISTANT_MESSAGE:
        state.messages.append(Message.from_dict(event.data["message"]))
    elif event.kind is SessionEventKind.TOOL_RESULT:
        result = ToolResult.from_dict(event.data["result"])
        state.messages.append(
            Message(
                role=MessageRole.TOOL,
                content=json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True),
                tool_call_id=result.call_id,
            )
        )
    elif event.kind is SessionEventKind.PLAN_UPDATED:
        state.current_plan = [PlanItem.from_dict(item) for item in event.data["items"]]
    elif event.kind is SessionEventKind.INTERACTION_REQUEST:
        pending = InteractionRequest.from_dict(event.data["request"])
    elif event.kind in {
        SessionEventKind.INTERACTION_DECISION,
        SessionEventKind.PERMISSION_DECISION,
    }:
        decision = InteractionDecision.from_dict(event.data["decision"])
        if pending is not None and pending.request_id == decision.request_id:
            pending = None
    elif event.kind is SessionEventKind.CONTEXT_BOUNDARY:
        if event.data.get("reason") == "user_compact":
            state.compact_completed_context()
        else:
            state.clear_context()
    elif event.kind is SessionEventKind.CONTEXT_CHECKPOINT:
        checkpoint = ActiveTaskCheckpoint.from_dict(event.data["checkpoint"])
        state.active_checkpoint = checkpoint
        state.execution_cycle = checkpoint.execution_cycle
        state.iteration_count = checkpoint.cycle_iteration
        state.cumulative_iteration_count = checkpoint.cumulative_iterations
    elif event.kind is SessionEventKind.TASK_TERMINATED:
        if event.data.get("resumable") is not True:
            state.active_task_start_index = None
            state.active_checkpoint = None
    return pending


def _title_for_task(task: str) -> str:
    if not isinstance(task, str):
        raise TypeError("task must be a string")
    normalized = " ".join(task.split())
    if not normalized:
        raise ValueError("task must not be empty")
    return normalized[:_TITLE_LIMIT]


def _require_session_id(session_id: object) -> str:
    if not isinstance(session_id, str):
        raise TypeError("session_id must be a string")
    try:
        parsed = UUID(session_id)
    except ValueError as exc:
        raise ValueError("session_id must be a UUID") from exc
    if str(parsed) != session_id:
        raise ValueError("session_id must use canonical UUID form")
    return session_id


def _read_json(path: Path, label: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PersistenceError(f"failed to read {label}") from exc


def _atomic_write_json(
    path: Path,
    value: dict[str, JsonValue],
    *,
    error_message: str,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f".tmp.{uuid4().hex[:12]}.tmp"
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(
                value,
                stream,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise PersistenceError(error_message) from exc


def _fsync_directory(directory: Path) -> None:
    directory_flag = getattr(os, "O_DIRECTORY", 0)
    if not directory_flag:
        return
    descriptor = os.open(directory, os.O_RDONLY | directory_flag)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _remove_new_session_directory(directory: Path) -> None:
    if not directory.exists():
        return
    for path in sorted(directory.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink(missing_ok=True)
        elif path.is_dir():
            path.rmdir()
    directory.rmdir()
