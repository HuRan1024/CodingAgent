"""Thread-safe, journal-first waiting for one session interaction."""

from __future__ import annotations

import threading
from uuid import UUID

from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    InteractionRequest,
)
from coding_agent.persistence.journal import (
    SessionEvent,
    SessionEventKind,
    SessionJournal,
)


class InteractionBusyError(RuntimeError):
    """Raised when one session already has a pending interaction."""


class InteractionBroker:
    def __init__(
        self,
        journal: SessionJournal,
        *,
        session_id: str,
        pending_request: InteractionRequest | None = None,
    ) -> None:
        if not isinstance(journal, SessionJournal):
            raise TypeError("journal must be SessionJournal")
        self._session_id = _require_session_id(session_id)
        if pending_request is not None:
            if not isinstance(pending_request, InteractionRequest):
                raise TypeError("pending_request must be InteractionRequest or None")
            if pending_request.session_id != self._session_id:
                raise ValueError("pending request must belong to broker session")
        self._journal = journal
        self._condition = threading.Condition()
        self._pending = (
            None
            if pending_request is None
            else InteractionRequest.from_dict(pending_request.to_dict())
        )
        self._decision: InteractionDecision | None = None
        self._waiting = False

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def journal(self) -> SessionJournal:
        return self._journal

    @property
    def pending_request(self) -> InteractionRequest | None:
        with self._condition:
            return (
                None
                if self._pending is None
                else InteractionRequest.from_dict(self._pending.to_dict())
            )

    def request(self, request: InteractionRequest) -> InteractionDecision:
        if not isinstance(request, InteractionRequest):
            raise TypeError("request must be InteractionRequest")
        if request.session_id != self._session_id:
            raise ValueError("interaction request belongs to another session")
        with self._condition:
            if self._waiting:
                raise InteractionBusyError("an interaction request is already pending")
            if self._pending is None:
                self._append(
                    SessionEventKind.INTERACTION_REQUEST,
                    {"request": request.to_dict()},
                )
                self._pending = InteractionRequest.from_dict(request.to_dict())
            elif self._pending.request_id != request.request_id:
                raise InteractionBusyError("an interaction request is already pending")
            self._waiting = True
            try:
                while self._decision is None:
                    self._condition.wait()
                return InteractionDecision.from_dict(self._decision.to_dict())
            finally:
                self._pending = None
                self._decision = None
                self._waiting = False

    def respond(self, decision: InteractionDecision) -> InteractionDecision:
        if not isinstance(decision, InteractionDecision):
            raise TypeError("decision must be InteractionDecision")
        with self._condition:
            pending = self._pending
            if pending is None:
                raise ValueError("there is no pending interaction request")
            if self._decision is not None:
                raise ValueError("pending interaction already has a decision")
            if decision.request_id != pending.request_id:
                raise ValueError("decision request_id does not match pending request")
            _validate_choice(pending, decision)
            kind = (
                SessionEventKind.PERMISSION_DECISION
                if pending.kind is InteractionKind.PERMISSION
                else SessionEventKind.INTERACTION_DECISION
            )
            self._append(kind, {"decision": decision.to_dict()})
            self._decision = InteractionDecision.from_dict(decision.to_dict())
            self._condition.notify_all()
            return InteractionDecision.from_dict(decision.to_dict())

    def cancel_pending(self) -> InteractionDecision:
        with self._condition:
            if self._pending is None:
                raise ValueError("there is no pending interaction request")
            request_id = self._pending.request_id
        return self.respond(
            InteractionDecision(
                request_id=request_id,
                choice="cancel",
            )
        )

    def discard_orphaned_pending(self) -> InteractionDecision:
        """Persist cancellation for a recovered request that has no waiting worker."""

        with self._condition:
            if self._pending is None:
                raise ValueError("there is no pending interaction request")
            if self._waiting:
                raise InteractionBusyError("a worker is waiting for the pending interaction")
            decision = InteractionDecision(
                request_id=self._pending.request_id,
                choice="cancel",
            )
            kind = (
                SessionEventKind.PERMISSION_DECISION
                if self._pending.kind is InteractionKind.PERMISSION
                else SessionEventKind.INTERACTION_DECISION
            )
            self._append(kind, {"decision": decision.to_dict()})
            self._pending = None
            self._decision = None
            return InteractionDecision.from_dict(decision.to_dict())

    def _append(self, kind: SessionEventKind, data: dict) -> None:
        event = SessionEvent(
            sequence=self._journal.next_sequence,
            kind=kind,
            data=data,
        )
        self._journal.append(event)


def _validate_choice(
    request: InteractionRequest,
    decision: InteractionDecision,
) -> None:
    if decision.choice == "cancel":
        return
    if request.kind is InteractionKind.ASK_USER and decision.choice == "respond":
        if decision.response is None:
            raise ValueError("free-form interaction response must not be empty")
        return
    if request.options:
        if decision.choice not in request.options:
            raise ValueError("decision choice is not offered by pending request")
        return
    raise ValueError("decision choice is not valid for pending request")


def _require_session_id(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("session_id must be a string")
    try:
        parsed = UUID(value)
    except ValueError as exc:
        raise ValueError("session_id must be a UUID") from exc
    if str(parsed) != value:
        raise ValueError("session_id must use canonical UUID form")
    return value
