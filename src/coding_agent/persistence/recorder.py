"""Strict journal-backed port for Controller session facts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from coding_agent.models.types import Message, PlanItem
from coding_agent.persistence.journal import (
    PersistenceError,
    SessionEvent,
    SessionEventKind,
    SessionJournal,
)
from coding_agent.session import ActiveTaskCheckpoint
from coding_agent.tools.base import ToolResult


class SessionRecordingError(RuntimeError):
    """Raised when a critical Controller fact cannot be journaled."""


class SessionRecorder(Protocol):
    def record_assistant(self, message: Message) -> None: ...

    def record_plan(self, items: Sequence[PlanItem]) -> None: ...

    def record_tool_result(self, result: ToolResult) -> None: ...

    def record_context_checkpoint(self, checkpoint: ActiveTaskCheckpoint) -> None: ...


class JournalSessionRecorder:
    """Append completed model, plan, and tool facts without duplicating gate results."""

    def __init__(self, journal: SessionJournal) -> None:
        if not isinstance(journal, SessionJournal):
            raise TypeError("journal must be SessionJournal")
        self._journal = journal

    def record_assistant(self, message: Message) -> None:
        self._append(
            SessionEventKind.ASSISTANT_MESSAGE,
            {"message": message.to_dict()},
        )

    def record_plan(self, items: Sequence[PlanItem]) -> None:
        self._append(
            SessionEventKind.PLAN_UPDATED,
            {"items": [item.to_dict() for item in items]},
        )

    def record_tool_result(self, result: ToolResult) -> None:
        events = self._read_events()
        if events and events[-1].kind is SessionEventKind.TOOL_RESULT:
            recorded = ToolResult.from_dict(events[-1].data["result"])
            if recorded.call_id == result.call_id:
                return
        self._append(
            SessionEventKind.TOOL_RESULT,
            {"result": result.to_dict()},
        )

    def record_context_checkpoint(self, checkpoint: ActiveTaskCheckpoint) -> None:
        if not isinstance(checkpoint, ActiveTaskCheckpoint):
            raise TypeError("checkpoint must be ActiveTaskCheckpoint")
        self._append(
            SessionEventKind.CONTEXT_CHECKPOINT,
            {"checkpoint": checkpoint.to_dict()},
        )

    def _append(self, kind: SessionEventKind, data: dict) -> None:
        try:
            self._journal.append(
                SessionEvent(
                    sequence=self._journal.next_sequence,
                    kind=kind,
                    data=data,
                )
            )
        except PersistenceError as exc:
            raise SessionRecordingError(
                f"session journal could not save {kind.value.replace('_', ' ')}"
            ) from exc

    def _read_events(self) -> list[SessionEvent]:
        try:
            return self._journal.read_valid()
        except PersistenceError as exc:
            raise SessionRecordingError("session journal could not be read") from exc
