import json
import shutil
from pathlib import Path

import pytest

import coding_agent.persistence.store as store_module
from coding_agent.interaction.types import InteractionKind, InteractionRequest
from coding_agent.models.types import AgentPhase, Message, MessageRole, PlanItem, PlanStatus
from coding_agent.persistence.journal import SessionEventKind
from coding_agent.persistence.store import (
    SessionRecoveryStatus,
    SessionStore,
    SnapshotWriteError,
)
from coding_agent.persistence.types import SessionProjectMismatch
from coding_agent.session import ActiveTaskCheckpoint


def _store(tmp_path: Path, name: str = "project") -> SessionStore:
    workspace = tmp_path / name
    workspace.mkdir()
    return SessionStore(workspace, state_root=tmp_path / "state")


def test_store_creates_project_metadata_and_isolated_session_files(tmp_path: Path) -> None:
    store = _store(tmp_path)

    first = store.create()
    second = store.create()

    assert first.metadata.project_id == store.project_id
    assert first.state.session_id == first.metadata.session_id
    assert first.state.workspace_root == str(store.workspace_root)
    assert first.metadata.session_id != second.metadata.session_id
    assert store.project_file.is_file()
    for recovery in (first, second):
        directory = store.session_directory(recovery.metadata.session_id)
        assert (directory / "metadata.json").is_file()
        assert (directory / "snapshot.json").is_file()
        assert (directory / "events.jsonl").is_file()
        assert (directory / "checkpoints").is_dir()
    assert store.session_directory(first.metadata.session_id) != store.session_directory(
        second.metadata.session_id
    )


def test_store_snapshots_and_restores_strict_state_and_pending_interaction(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    created = store.create()
    created.state.messages.extend(
        [
            Message(role=MessageRole.USER, content="inspect"),
            Message(
                role=MessageRole.ASSISTANT,
                content="answer",
                reasoning_content="reasoning",
            ),
        ]
    )
    created.state.current_plan.append(
        PlanItem(
            id="step-1",
            description="Inspect state",
            status=PlanStatus.IN_PROGRESS,
            verification="Read snapshot",
        )
    )
    request = InteractionRequest.new(
        session_id=created.state.session_id,
        kind=InteractionKind.ASK_USER,
        body="Choose a file",
        options=["README.md"],
    )

    store.snapshot(created.state, pending_interaction=request)
    restored = store.resume(created.state.session_id)

    assert restored.status is SessionRecoveryStatus.READY
    assert restored.state.to_dict() == created.state.to_dict()
    assert restored.pending_interaction == request
    assert restored.last_sequence == 0


def test_store_replays_journal_tail_and_marks_unfinished_task_interrupted(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    created = store.create()
    store.append_event(
        created.state.session_id,
        SessionEventKind.USER_MESSAGE,
        {"message": Message(role=MessageRole.USER, content="unfinished").to_dict()},
    )

    restored = store.resume(created.state.session_id)

    assert restored.status is SessionRecoveryStatus.INTERRUPTED
    assert [message.content for message in restored.state.messages] == ["unfinished"]
    assert restored.state.active_task_start_index == 0
    assert restored.last_sequence == 1


def test_store_replays_pending_interaction_without_calling_external_code(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    created = store.create()
    request = InteractionRequest.new(
        session_id=created.state.session_id,
        kind=InteractionKind.PERMISSION,
        body="Allow command?",
        options=["allow", "deny"],
    )
    store.append_event(
        created.state.session_id,
        SessionEventKind.INTERACTION_REQUEST,
        {"request": request.to_dict()},
    )

    restored = store.resume(created.state.session_id)

    assert restored.pending_interaction == request
    assert restored.last_sequence == 1


def test_store_replays_latest_active_context_checkpoint(tmp_path: Path) -> None:
    store = _store(tmp_path)
    created = store.create()
    checkpoint = ActiveTaskCheckpoint(
        original_request="创建 2048 网页游戏",
        phase=AgentPhase.EXECUTING,
        execution_cycle=3,
        cycle_iteration=4,
        cumulative_iterations=124,
        compacted_through_message_index=12,
        compaction_count=2,
        next_action="验证移动和合并逻辑",
    )
    store.append_event(
        created.state.session_id,
        SessionEventKind.CONTEXT_CHECKPOINT,
        {"checkpoint": checkpoint.to_dict()},
    )

    restored = store.resume(created.state.session_id)

    assert restored.state.active_checkpoint == checkpoint
    assert restored.state.execution_cycle == 3
    assert restored.state.cumulative_iteration_count == 124


def test_resumable_termination_keeps_interrupted_task_during_journal_replay(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    created = store.create()
    store.append_event(
        created.state.session_id,
        SessionEventKind.USER_MESSAGE,
        {"message": Message(role=MessageRole.USER, content="完成长任务").to_dict()},
    )
    checkpoint = ActiveTaskCheckpoint(
        original_request="完成长任务",
        phase=AgentPhase.EXECUTING,
        compacted_through_message_index=1,
        compaction_count=1,
        next_action="继续实现",
    )
    store.append_event(
        created.state.session_id,
        SessionEventKind.CONTEXT_CHECKPOINT,
        {"checkpoint": checkpoint.to_dict()},
    )
    store.append_event(
        created.state.session_id,
        SessionEventKind.TASK_TERMINATED,
        {"reason": "model_failure", "resumable": True},
    )

    restored = store.resume(created.state.session_id)

    assert restored.status is SessionRecoveryStatus.INTERRUPTED
    assert restored.state.active_task_start_index == 0
    assert restored.state.active_checkpoint == checkpoint


def test_snapshot_replace_failure_preserves_previous_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _store(tmp_path)
    created = store.create()
    created.state.messages.append(Message(role=MessageRole.USER, content="old"))
    store.snapshot(created.state)
    snapshot_path = store.session_directory(created.state.session_id) / "snapshot.json"
    original = snapshot_path.read_bytes()
    created.state.messages.append(Message(role=MessageRole.USER, content="new"))

    def fail_replace(source: object, destination: object) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(store_module.os, "replace", fail_replace)

    with pytest.raises(SnapshotWriteError, match="snapshot"):
        store.snapshot(created.state)

    assert snapshot_path.read_bytes() == original
    assert list(snapshot_path.parent.glob(".*.tmp")) == []


def test_store_rename_archive_and_list_without_deleting_session(tmp_path: Path) -> None:
    store = _store(tmp_path)
    created = store.create()
    session_id = created.state.session_id

    renamed = store.rename(session_id, "Renamed session")
    archived = store.archive(session_id)

    assert renamed.title == "Renamed session"
    assert archived.archived is True
    assert store.list() == []
    assert [metadata.session_id for metadata in store.list(include_archived=True)] == [session_id]
    assert store.session_directory(session_id).is_dir()


def test_snapshot_sets_deterministic_title_from_first_user_task(tmp_path: Path) -> None:
    store = _store(tmp_path)
    created = store.create()
    task = "  inspect   " + "x" * 100
    created.state.messages.append(Message(role=MessageRole.USER, content=task))

    store.snapshot(created.state)
    restored = store.resume(created.state.session_id)

    assert restored.metadata.title == ("inspect " + "x" * 100)[:80]


def test_store_rejects_session_copied_under_another_project(tmp_path: Path) -> None:
    first = _store(tmp_path, "first")
    second = _store(tmp_path, "second")
    created = first.create()
    shutil.copytree(
        first.session_directory(created.state.session_id),
        second.session_directory(created.state.session_id),
    )

    with pytest.raises(SessionProjectMismatch):
        second.resume(created.state.session_id)


def test_store_rejects_snapshot_state_bound_to_another_workspace(tmp_path: Path) -> None:
    store = _store(tmp_path)
    created = store.create()
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    snapshot_path = store.session_directory(created.state.session_id) / "snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    snapshot["state"]["workspace_root"] = str(other_workspace)
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")

    with pytest.raises(ValueError, match="workspace"):
        store.resume(created.state.session_id)


def test_clear_context_is_journaled_before_active_state_is_reset(tmp_path: Path) -> None:
    store = _store(tmp_path)
    created = store.create()
    created.state.messages.append(Message(role=MessageRole.USER, content="auditable"))
    store.snapshot(created.state)

    store.clear_context(created.state)
    restored = store.resume(created.state.session_id)

    assert restored.state.messages == []
    assert restored.state.current_plan == []
    assert [event.kind for event in store.journal(created.state.session_id).read_valid()] == [
        SessionEventKind.CONTEXT_BOUNDARY
    ]
