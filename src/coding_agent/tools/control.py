"""Model-facing tools for plan updates and explicit completion requests."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from coding_agent.models.types import (
    JsonValue,
    PlanItem,
    PlanStatus,
    _require_nonempty_string,
)
from coding_agent.planning.manager import PlanManager
from coding_agent.tools.base import (
    ToolContext,
    ToolExecutionError,
    ToolOutcome,
    ToolSpec,
)


@dataclass(frozen=True, slots=True)
class FinishRequest:
    summary: str
    verification: str
    limitations: str

    def __post_init__(self) -> None:
        _require_nonempty_string(self.summary, "FinishRequest.summary")
        _require_nonempty_string(self.verification, "FinishRequest.verification")
        if not isinstance(self.limitations, str):
            raise TypeError("FinishRequest.limitations must be a string")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "summary": self.summary,
            "verification": self.verification,
            "limitations": self.limitations,
        }

    @classmethod
    def from_mapping(cls, value: Mapping[str, JsonValue]) -> FinishRequest:
        return cls(
            summary=value["summary"],
            verification=value["verification"],
            limitations=value["limitations"],
        )


_PLAN_ITEM_SCHEMA: dict[str, JsonValue] = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "minLength": 1},
        "description": {"type": "string", "minLength": 1},
        "status": {
            "type": "string",
            "enum": [status.value for status in PlanStatus],
        },
        "verification": {"type": "string", "minLength": 1},
    },
    "required": ["id", "description", "status", "verification"],
    "additionalProperties": False,
}


class UpdatePlanTool:
    spec = ToolSpec(
        name="update_plan",
        description="Create or atomically update the complete task plan.",
        parameters={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "items": _PLAN_ITEM_SCHEMA,
                }
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    )

    def __init__(self, manager: PlanManager) -> None:
        if not isinstance(manager, PlanManager):
            raise TypeError("manager must be PlanManager")
        self.manager = manager

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        items_value = arguments["items"]
        assert isinstance(items_value, list)
        try:
            items = [PlanItem.from_dict(item) for item in items_value]
            updated = self.manager.update(items)
        except (TypeError, ValueError) as exc:
            raise ToolExecutionError(
                "invalid_plan",
                "plan update was rejected",
                {"reason": str(exc)},
            ) from exc
        return ToolOutcome(data={"items": [item.to_dict() for item in updated]})


class FinishTaskTool:
    spec = ToolSpec(
        name="finish_task",
        description="Request task completion for Controller policy evaluation.",
        parameters={
            "type": "object",
            "properties": {
                "summary": {"type": "string", "minLength": 1},
                "verification": {"type": "string", "minLength": 1},
                "limitations": {"type": "string"},
            },
            "required": ["summary", "verification", "limitations"],
            "additionalProperties": False,
        },
    )

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        return ToolOutcome(data=FinishRequest.from_mapping(arguments).to_dict())
