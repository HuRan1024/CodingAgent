"""Atomic validation and storage for task plan snapshots."""

from __future__ import annotations

import hashlib
import json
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
        self._structure_version = 1 if state.current_plan else 0
        self._structure_digest = (
            _structure_digest(state.current_plan) if state.current_plan else None
        )
        self._approved_version: int | None = None

    @property
    def has_plan(self) -> bool:
        return bool(self._state.current_plan)

    @property
    def is_complete(self) -> bool:
        return self.has_plan and all(
            item.status is PlanStatus.COMPLETED for item in self._state.current_plan
        )

    @property
    def history(self) -> tuple[tuple[PlanItem, ...], ...]:
        return tuple(_snapshot(revision) for revision in self._history)

    @property
    def items(self) -> tuple[PlanItem, ...]:
        return _snapshot(self._state.current_plan)

    @property
    def structure_version(self) -> int:
        return self._structure_version

    @property
    def structure_digest(self) -> str | None:
        return self._structure_digest

    @property
    def approved_version(self) -> int | None:
        return self._approved_version

    @property
    def is_approved(self) -> bool:
        return (
            self.has_plan
            and self._approved_version is not None
            and self._approved_version == self._structure_version
        )

    def reset(self) -> None:
        self._state.current_plan = []
        self._history.clear()
        self._structure_version = 0
        self._structure_digest = None
        self._approved_version = None

    def approve(self, version: int) -> None:
        if type(version) is not int:
            raise TypeError("version must be an integer")
        if not self.has_plan or self._structure_version < 1:
            raise PlanValidationError("cannot approve without a valid plan")
        if version != self._structure_version:
            raise PlanValidationError(
                f"cannot approve stale plan version {version}; current version is "
                f"{self._structure_version}"
            )
        self._approved_version = version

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
        if sum(item.status is PlanStatus.IN_PROGRESS for item in candidate_snapshot) > 1:
            raise PlanValidationError("plan may contain at most one in_progress item")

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
                "cannot remove unfinished plan items: " + ", ".join(removed_unfinished)
            )

        candidate_digest = _structure_digest(candidate_snapshot)
        structure_changed = candidate_digest != self._structure_digest
        self._state.current_plan = list(_snapshot(candidate_snapshot))
        if structure_changed:
            self._structure_version += 1
            self._structure_digest = candidate_digest
            self._approved_version = None
        self._history.append(_snapshot(candidate_snapshot))
        return _snapshot(candidate_snapshot)


def _structure_digest(items: Iterable[PlanItem]) -> str:
    structure = [
        {
            "id": item.id,
            "description": item.description,
            "verification": item.verification,
        }
        for item in items
    ]
    canonical = json.dumps(
        structure,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()
