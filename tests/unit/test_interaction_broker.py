import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest

from coding_agent.interaction.broker import InteractionBroker, InteractionBusyError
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


def _request(session_id: str, *, body: str = "Choose") -> InteractionRequest:
    return InteractionRequest.new(
        session_id=session_id,
        kind=InteractionKind.ASK_USER,
        body=body,
        options=["yes", "no"],
    )


def _wait_for_pending(broker: InteractionBroker) -> InteractionRequest:
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        pending = broker.pending_request
        if pending is not None:
            return pending
        time.sleep(0.005)
    raise AssertionError("broker did not publish a pending request")


def _start_request(
    broker: InteractionBroker,
    request: InteractionRequest,
) -> tuple[threading.Thread, list[InteractionDecision]]:
    decisions: list[InteractionDecision] = []
    worker = threading.Thread(
        target=lambda: decisions.append(broker.request(request)),
        daemon=True,
    )
    worker.start()
    return worker, decisions


def test_broker_persists_request_before_waiting_and_decision_before_waking(
    tmp_path: Path,
) -> None:
    session_id = str(uuid4())
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    broker = InteractionBroker(journal, session_id=session_id)
    request = _request(session_id)
    worker, decisions = _start_request(broker, request)

    pending = _wait_for_pending(broker)
    assert pending.request_id == request.request_id
    assert [event.kind for event in journal.read_valid()] == [SessionEventKind.INTERACTION_REQUEST]

    decision = InteractionDecision(request_id=request.request_id, choice="yes")
    broker.respond(decision)
    worker.join(timeout=1.0)

    assert not worker.is_alive()
    assert decisions == [decision]
    assert [event.kind for event in journal.read_valid()] == [
        SessionEventKind.INTERACTION_REQUEST,
        SessionEventKind.INTERACTION_DECISION,
    ]


def test_broker_allows_only_one_pending_request(tmp_path: Path) -> None:
    session_id = str(uuid4())
    broker = InteractionBroker(
        SessionJournal.create(tmp_path / "events.jsonl"),
        session_id=session_id,
    )
    first = _request(session_id, body="First")
    worker, _ = _start_request(broker, first)
    _wait_for_pending(broker)

    with pytest.raises(InteractionBusyError, match="pending"):
        broker.request(_request(session_id, body="Second"))

    broker.respond(InteractionDecision(request_id=first.request_id, choice="no"))
    worker.join(timeout=1.0)


def test_broker_rejects_wrong_request_or_choice_without_waking_worker(
    tmp_path: Path,
) -> None:
    session_id = str(uuid4())
    broker = InteractionBroker(
        SessionJournal.create(tmp_path / "events.jsonl"),
        session_id=session_id,
    )
    request = _request(session_id)
    worker, _ = _start_request(broker, request)
    _wait_for_pending(broker)

    with pytest.raises(ValueError, match="request_id"):
        broker.respond(InteractionDecision(request_id=str(uuid4()), choice="yes"))
    with pytest.raises(ValueError, match="choice"):
        broker.respond(InteractionDecision(request_id=request.request_id, choice="unexpected"))
    assert worker.is_alive()

    broker.respond(InteractionDecision(request_id=request.request_id, choice="no"))
    worker.join(timeout=1.0)


def test_broker_cancellation_persists_denying_decision_and_wakes_worker(
    tmp_path: Path,
) -> None:
    session_id = str(uuid4())
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    broker = InteractionBroker(journal, session_id=session_id)
    request = _request(session_id)
    worker, decisions = _start_request(broker, request)
    _wait_for_pending(broker)

    cancelled = broker.cancel_pending()
    worker.join(timeout=1.0)

    assert cancelled.choice == "cancel"
    assert decisions == [cancelled]
    assert journal.read_valid()[-1].data["decision"]["choice"] == "cancel"


def test_recovered_request_waits_with_original_id_without_duplicate_event(
    tmp_path: Path,
) -> None:
    session_id = str(uuid4())
    request = _request(session_id)
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    journal.append(
        SessionEvent(
            sequence=1,
            kind=SessionEventKind.INTERACTION_REQUEST,
            data={"request": request.to_dict()},
        )
    )
    broker = InteractionBroker(
        journal,
        session_id=session_id,
        pending_request=request,
    )

    worker, decisions = _start_request(broker, request)
    pending = _wait_for_pending(broker)
    broker.respond(
        InteractionDecision(
            request_id=pending.request_id,
            choice="yes",
            response="original answer",
        )
    )
    worker.join(timeout=1.0)

    assert decisions[0].request_id == request.request_id
    assert decisions[0].response == "original answer"
    assert [event.kind for event in journal.read_valid()] == [
        SessionEventKind.INTERACTION_REQUEST,
        SessionEventKind.INTERACTION_DECISION,
    ]


def test_broker_rejects_request_from_another_session(tmp_path: Path) -> None:
    broker = InteractionBroker(
        SessionJournal.create(tmp_path / "events.jsonl"),
        session_id=str(uuid4()),
    )

    with pytest.raises(ValueError, match="session"):
        broker.request(_request(str(uuid4())))
