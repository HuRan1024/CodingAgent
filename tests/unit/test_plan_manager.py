import pytest

from coding_agent.agent.state import AgentStateMachine, InvalidTransition
from coding_agent.models.types import AgentPhase, PlanItem, PlanStatus
from coding_agent.planning.manager import PlanManager, PlanValidationError
from coding_agent.session import SessionState


def _item(
    identifier: str,
    status: PlanStatus,
    *,
    description: str | None = None,
    verification: str | None = None,
) -> PlanItem:
    return PlanItem(
        id=identifier,
        description=description or f"Complete {identifier}",
        status=status,
        verification=verification or f"Verify {identifier}",
    )


def test_state_machine_rejects_planning_to_completed_without_mutating_phase():
    machine = AgentStateMachine(AgentPhase.PLANNING)

    with pytest.raises(InvalidTransition, match="planning.*completed"):
        machine.transition_to(AgentPhase.COMPLETED)

    assert machine.phase is AgentPhase.PLANNING


@pytest.mark.parametrize(
    ("start", "target"),
    [
        (AgentPhase.INITIALIZING, AgentPhase.PLANNING),
        (AgentPhase.PLANNING, AgentPhase.EXECUTING),
        (AgentPhase.PLANNING, AgentPhase.WAITING_FOR_USER),
        (AgentPhase.EXECUTING, AgentPhase.WAITING_FOR_USER),
        (AgentPhase.EXECUTING, AgentPhase.PLANNING),
        (AgentPhase.WAITING_FOR_USER, AgentPhase.PLANNING),
        (AgentPhase.WAITING_FOR_USER, AgentPhase.EXECUTING),
        (AgentPhase.EXECUTING, AgentPhase.VERIFYING),
        (AgentPhase.VERIFYING, AgentPhase.WAITING_FOR_USER),
        (AgentPhase.VERIFYING, AgentPhase.EXECUTING),
        (AgentPhase.VERIFYING, AgentPhase.COMPLETED),
        (AgentPhase.EXECUTING, AgentPhase.CANCELLED),
        (AgentPhase.PLANNING, AgentPhase.FAILED),
        (AgentPhase.WAITING_FOR_USER, AgentPhase.CANCELLED),
    ],
)
def test_state_machine_accepts_declared_transitions(start, target):
    machine = AgentStateMachine(start)

    assert machine.transition_to(target) is target
    assert machine.phase is target


def test_plan_manager_rejects_empty_plan(tmp_path):
    manager = PlanManager(SessionState.new(tmp_path))

    with pytest.raises(PlanValidationError, match="at least one"):
        manager.update([])


def test_plan_manager_rejects_duplicate_ids_without_mutating_plan(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update([_item("existing", PlanStatus.PENDING)])
    before = [entry.to_dict() for entry in state.current_plan]

    with pytest.raises(PlanValidationError, match="unique"):
        manager.update(
            [
                _item("duplicate", PlanStatus.PENDING),
                _item("duplicate", PlanStatus.IN_PROGRESS),
            ]
        )

    assert [entry.to_dict() for entry in state.current_plan] == before
    assert len(manager.history) == 1


def test_plan_manager_allows_at_most_one_in_progress_item(tmp_path):
    manager = PlanManager(SessionState.new(tmp_path))

    with pytest.raises(PlanValidationError, match="one in_progress"):
        manager.update(
            [
                _item("one", PlanStatus.IN_PROGRESS),
                _item("two", PlanStatus.IN_PROGRESS),
            ]
        )


def test_plan_manager_rejects_new_item_already_completed(tmp_path):
    manager = PlanManager(SessionState.new(tmp_path))

    with pytest.raises(PlanValidationError, match="new plan item.*completed"):
        manager.update([_item("one", PlanStatus.COMPLETED)])


@pytest.mark.parametrize("initial", [PlanStatus.PENDING, PlanStatus.BLOCKED])
def test_plan_manager_rejects_skipping_directly_to_completed(tmp_path, initial):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update([_item("one", initial)])

    with pytest.raises(PlanValidationError, match="invalid plan status transition"):
        manager.update([_item("one", PlanStatus.COMPLETED)])

    assert state.current_plan[0].status is initial


def test_plan_manager_rejects_removing_unfinished_item(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update(
        [
            _item("active", PlanStatus.IN_PROGRESS),
            _item("blocked", PlanStatus.BLOCKED),
        ]
    )

    with pytest.raises(PlanValidationError, match="unfinished"):
        manager.update([_item("blocked", PlanStatus.BLOCKED)])

    assert [entry.id for entry in state.current_plan] == ["active", "blocked"]


def test_plan_manager_rejects_removing_blocked_item(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update([_item("blocked", PlanStatus.BLOCKED)])

    with pytest.raises(PlanValidationError, match="unfinished"):
        manager.update([_item("replacement", PlanStatus.PENDING)])

    assert [entry.id for entry in state.current_plan] == ["blocked"]


def test_plan_manager_allows_completed_item_to_reopen_for_failed_verification(
    tmp_path,
):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update([_item("one", PlanStatus.IN_PROGRESS)])
    manager.update([_item("one", PlanStatus.COMPLETED)])

    updated = manager.update([_item("one", PlanStatus.IN_PROGRESS)])

    assert updated[0].status is PlanStatus.IN_PROGRESS
    assert state.current_plan[0].status is PlanStatus.IN_PROGRESS


def test_plan_update_is_atomic_when_one_transition_is_invalid(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update(
        [
            _item("one", PlanStatus.PENDING),
            _item("two", PlanStatus.PENDING),
        ]
    )
    before = [entry.to_dict() for entry in state.current_plan]

    with pytest.raises(PlanValidationError):
        manager.update(
            [
                _item("one", PlanStatus.COMPLETED),
                _item("two", PlanStatus.IN_PROGRESS),
            ]
        )

    assert [entry.to_dict() for entry in state.current_plan] == before


def test_plan_manager_accepts_refined_text_and_completed_item_removal(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update(
        [
            _item("done", PlanStatus.IN_PROGRESS),
            _item("remaining", PlanStatus.PENDING),
        ]
    )
    manager.update(
        [
            _item(
                "done",
                PlanStatus.COMPLETED,
                description="Refined description",
                verification="Run the focused test",
            ),
            _item("remaining", PlanStatus.IN_PROGRESS),
        ]
    )
    manager.update(
        [
            _item(
                "done",
                PlanStatus.COMPLETED,
                description="Refined description",
                verification="Run the focused test",
            ),
            _item("remaining", PlanStatus.COMPLETED),
        ]
    )

    updated = manager.update(
        [
            _item("remaining", PlanStatus.COMPLETED),
        ]
    )

    assert [entry.id for entry in updated] == ["remaining"]
    assert manager.history[1][0].description == "Refined description"


def test_plan_manager_returns_isolated_plan_and_history_snapshots(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    source = _item("one", PlanStatus.PENDING)

    returned = manager.update([source])
    source.description = "mutated source"
    returned[0].description = "mutated return"
    first_history = manager.history
    first_history[0][0].description = "mutated history view"

    assert state.current_plan[0].description == "Complete one"
    assert manager.history[0][0].description == "Complete one"


def test_plan_manager_reports_plan_presence_and_completion(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)

    assert manager.has_plan is False
    assert manager.is_complete is False

    manager.update([_item("one", PlanStatus.IN_PROGRESS)])
    assert manager.has_plan is True
    assert manager.is_complete is False

    manager.update([_item("one", PlanStatus.COMPLETED)])
    assert manager.is_complete is True

    manager.reset()
    assert state.current_plan == []
    assert manager.history == ()


def test_plan_structure_version_starts_at_one_and_ignores_status_changes(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)

    manager.update([_item("one", PlanStatus.PENDING)])
    initial_digest = manager.structure_digest
    manager.approve(manager.structure_version)
    manager.update([_item("one", PlanStatus.IN_PROGRESS)])
    manager.update([_item("one", PlanStatus.COMPLETED)])

    assert manager.structure_version == 1
    assert manager.structure_digest == initial_digest
    assert manager.approved_version == 1
    assert manager.is_approved is True


@pytest.mark.parametrize(
    "changed",
    [
        _item("one", PlanStatus.PENDING, description="Rewritten step"),
        _item("one", PlanStatus.PENDING, verification="Run a different check"),
    ],
)
def test_structural_text_change_increments_version_and_revokes_approval(
    tmp_path,
    changed,
):
    manager = PlanManager(SessionState.new(tmp_path))
    manager.update([_item("one", PlanStatus.PENDING)])
    original_digest = manager.structure_digest
    manager.approve(1)

    manager.update([changed])

    assert manager.structure_version == 2
    assert manager.structure_digest != original_digest
    assert manager.approved_version is None
    assert manager.is_approved is False


def test_adding_plan_item_increments_version_and_revokes_approval(tmp_path):
    manager = PlanManager(SessionState.new(tmp_path))
    manager.update([_item("one", PlanStatus.PENDING)])
    manager.approve(1)

    manager.update(
        [
            _item("one", PlanStatus.PENDING),
            _item("two", PlanStatus.PENDING),
        ]
    )

    assert manager.structure_version == 2
    assert manager.is_approved is False


def test_plan_manager_rejects_stale_or_missing_plan_approval(tmp_path):
    manager = PlanManager(SessionState.new(tmp_path))

    with pytest.raises(PlanValidationError, match="valid plan"):
        manager.approve(0)

    manager.update([_item("one", PlanStatus.PENDING)])
    with pytest.raises(PlanValidationError, match="version"):
        manager.approve(2)

    assert manager.approved_version is None


def test_plan_manager_reset_clears_structure_and_approval_state(tmp_path):
    manager = PlanManager(SessionState.new(tmp_path))
    manager.update([_item("one", PlanStatus.PENDING)])
    manager.approve(1)

    manager.reset()

    assert manager.structure_version == 0
    assert manager.structure_digest is None
    assert manager.approved_version is None
    assert manager.is_approved is False
