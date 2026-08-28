"""Atomic validation and storage for task plan snapshots."""

from __future__ import annotations

from collections.abc import Iterable

from coding_agent.models.types import PlanItem, PlanStatus
from coding_agent.session import SessionState


class PlanValidationError(ValueError):
    """Raised when a complete plan snapshot violates plan invariants."""


_PLAN_TRANSITIONS: dict[PlanStatus, set[PlanStatus]] = {
    PlanStatus.PENDING: {
        PlanStatus.PENDING,
        PlanStatus.IN_PROGRESS,
        PlanStatus.BLOCKED,
    },
    PlanStatus.IN_PROGRESS: set(PlanStatus),
    PlanStatus.BLOCKED: {
        PlanStatus.PENDING,
        PlanStatus.IN_PROGRESS,
        PlanStatus.BLOCKED,
    },
    PlanStatus.COMPLETED: {
        PlanStatus.IN_PROGRESS,
        PlanStatus.COMPLETED,
    },
}


def _clone_item(item: PlanItem) -> PlanItem:
    return PlanItem.from_dict(item.to_dict())


def _snapshot(items: Iterable[PlanItem]) -> tuple[PlanItem, ...]:
    return tuple(_clone_item(item) for item in items)


class PlanManager:
    def __init__(self, state: SessionState) -> None:
        if not isinstance(state, SessionState):
            raise TypeError("state must be SessionState")
        self._state = state
        self._history: list[tuple[PlanItem, ...]] = []

    @property
    def has_plan(self) -> bool:
        return bool(self._state.current_plan)

    @property
    def is_complete(self) -> bool:
        return self.has_plan and all(
            item.status is PlanStatus.COMPLETED
            for item in self._state.current_plan
        )

    @property
    def history(self) -> tuple[tuple[PlanItem, ...], ...]:
        return tuple(_snapshot(revision) for revision in self._history)

    def reset(self) -> None:
        self._state.current_plan = []
        self._history.clear()

    def update(self, items: Iterable[PlanItem]) -> tuple[PlanItem, ...]:
        candidates = list(items)
        if any(not isinstance(item, PlanItem) for item in candidates):
            raise TypeError("items must contain only PlanItem values")
        candidate_snapshot = list(_snapshot(candidates))
        if not candidate_snapshot:
            raise PlanValidationError("plan must contain at least one item")

        identifiers = [item.id for item in candidate_snapshot]
        if len(set(identifiers)) != len(identifiers):
            raise PlanValidationError("plan item IDs must be unique")
        if sum(
            item.status is PlanStatus.IN_PROGRESS for item in candidate_snapshot
        ) > 1:
            raise PlanValidationError(
                "plan may contain at most one in_progress item"
            )

        current_by_id = {item.id: item for item in self._state.current_plan}
        candidate_by_id = {item.id: item for item in candidate_snapshot}
        for item in candidate_snapshot:
            previous = current_by_id.get(item.id)
            if previous is None:
                if item.status is PlanStatus.COMPLETED:
                    raise PlanValidationError(
                        f"new plan item {item.id!r} cannot start as completed"
                    )
                continue
            if item.status not in _PLAN_TRANSITIONS[previous.status]:
                raise PlanValidationError(
                    "invalid plan status transition for "
                    f"{item.id!r}: {previous.status.value} -> {item.status.value}"
                )

        removed_unfinished = sorted(
            item.id
            for item in self._state.current_plan
            if item.id not in candidate_by_id
            and item.status
            in {
                PlanStatus.PENDING,
                PlanStatus.IN_PROGRESS,
                PlanStatus.BLOCKED,
            }
        )
        if removed_unfinished:
            raise PlanValidationError(
                "cannot remove unfinished plan items: "
                + ", ".join(removed_unfinished)
            )

        self._state.current_plan = list(_snapshot(candidate_snapshot))
        self._history.append(_snapshot(candidate_snapshot))
        return _snapshot(candidate_snapshot)
