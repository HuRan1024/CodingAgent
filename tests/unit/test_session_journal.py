from pathlib import Path

import pytest

from coding_agent.models.types import AgentPhase, Message, MessageRole
from coding_agent.persistence.journal import (
    JournalCorruptionError,
    JournalSequenceError,
    SessionEvent,
    SessionEventKind,
    SessionJournal,
)
from coding_agent.session import ActiveTaskCheckpoint


def _user_event(sequence: int, content: str = "inspect") -> SessionEvent:
    return SessionEvent(
        sequence=sequence,
        kind=SessionEventKind.USER_MESSAGE,
        data={
            "message": Message(role=MessageRole.USER, content=content).to_dict(),
        },
    )


def test_journal_appends_newline_delimited_events_and_reads_them_back(
    tmp_path: Path,
) -> None:
    path = tmp_path / "events.jsonl"
    journal = SessionJournal.create(path)

    first = journal.append(_user_event(1, "first"))
    second = journal.append(_user_event(2, "second"))

    assert [event.to_dict() for event in journal.read_valid()] == [
        first.to_dict(),
        second.to_dict(),
    ]
    assert path.read_bytes().count(b"\n") == 2
    assert journal.next_sequence == 3


def test_journal_ignores_only_incomplete_tail_without_rewriting_file(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = SessionJournal.create(path)
    journal.append(_user_event(1))
    with path.open("ab") as stream:
        stream.write(b'{"sequence":2')
    original = path.read_bytes()

    recovered = journal.read_valid()

    assert [event.sequence for event in recovered] == [1]
    assert path.read_bytes() == original


def test_journal_rejects_corruption_before_the_incomplete_tail(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = SessionJournal.create(path)
    journal.append(_user_event(1))
    with path.open("ab") as stream:
        stream.write(b"not-json\n")
        stream.write(b'{"sequence":3')

    with pytest.raises(JournalCorruptionError, match="line 2"):
        journal.read_valid()


def test_journal_rejects_invalid_final_record_when_it_has_a_newline(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = SessionJournal.create(path)
    journal.append(_user_event(1))
    with path.open("ab") as stream:
        stream.write(b"not-json\n")

    with pytest.raises(JournalCorruptionError, match="line 2"):
        journal.read_valid()


def test_journal_does_not_append_behind_an_incomplete_tail(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = SessionJournal.create(path)
    journal.append(_user_event(1))
    with path.open("ab") as stream:
        stream.write(b'{"sequence":2')
    original = path.read_bytes()

    with pytest.raises(JournalCorruptionError, match="incomplete tail"):
        journal.append(_user_event(2))

    assert path.read_bytes() == original


@pytest.mark.parametrize("sequence", [1, 3])
def test_journal_rejects_duplicate_or_skipped_sequence(
    tmp_path: Path,
    sequence: int,
) -> None:
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    journal.append(_user_event(1))

    with pytest.raises(JournalSequenceError, match="expected sequence 2"):
        journal.append(_user_event(sequence))


def test_journal_rejects_non_contiguous_sequence_while_reading(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = SessionJournal.create(path)
    journal.append(_user_event(1))
    encoded = _user_event(3).to_json_line()
    with path.open("ab") as stream:
        stream.write(encoded)

    with pytest.raises(JournalSequenceError, match="expected sequence 2"):
        journal.read_valid()


def test_session_event_rejects_wrong_payload_for_kind() -> None:
    with pytest.raises(TypeError, match="USER_MESSAGE"):
        SessionEvent(
            sequence=1,
            kind=SessionEventKind.USER_MESSAGE,
            data={"unexpected": "value"},
        )


def test_journal_round_trips_active_context_checkpoint(tmp_path: Path) -> None:
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    checkpoint = ActiveTaskCheckpoint(
        original_request="继续复杂任务",
        phase=AgentPhase.EXECUTING,
        execution_cycle=2,
        cycle_iteration=1,
        cumulative_iterations=61,
        compacted_through_message_index=8,
        compaction_count=1,
        next_action="继续当前计划步骤",
    )

    journal.append(
        SessionEvent(
            sequence=1,
            kind=SessionEventKind.CONTEXT_CHECKPOINT,
            data={"checkpoint": checkpoint.to_dict()},
        )
    )

    assert journal.read_valid()[0].data == {"checkpoint": checkpoint.to_dict()}
