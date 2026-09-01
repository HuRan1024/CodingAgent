"""Model-facing tools for plan updates and explicit completion requests."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import InteractionKind, InteractionRequest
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
            "description": (
                "Use pending -> in_progress -> completed for the normal path. New items may "
                "start as pending, in_progress, or blocked. New items cannot start as "
                "completed. A blocked item must return to pending or in_progress before "
                "completed; a "
                "completed item may stay completed or reopen as in_progress. At most one "
                "item may be in_progress."
            ),
        },
        "verification": {
            "type": "string",
            "minLength": 1,
            "description": (
                "Acceptance criterion for this item. After approval, preserve this text "
                "exactly during status-only updates. Do not replace it with observed results; "
                "report those through finish_task.verification."
            ),
        },
    },
    "required": ["id", "description", "status", "verification"],
    "additionalProperties": False,
}


class UpdatePlanTool:
    spec = ToolSpec(
        name="update_plan",
        description=(
            "Create or atomically update the complete task plan. Use pending -> "
            "in_progress -> completed and keep at most one in_progress item. When advancing, "
            "complete the current item and start the next in the same update. Do not add a "
            "meta item for creating, updating, or submitting the plan. New items may start "
            "as pending, in_progress, or blocked, but never completed. A blocked item must "
            "return to pending or in_progress before completed; a completed item may stay "
            "completed or reopen as in_progress. After approval, status-only updates must "
            "copy every id, description, and verification exactly and change only status; "
            "otherwise approval is revoked and submit_plan is required again."
        ),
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


class SubmitPlanTool:
    spec = ToolSpec(
        name="submit_plan",
        description=(
            "Submit the current plan once for explicit user approval. Treat only "
            "approved=true as approval. If approved=false, follow the feedback and revise "
            "the plan instead of resubmitting the same plan."
        ),
        parameters={
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    )

    def __init__(
        self,
        manager: PlanManager,
        broker: InteractionBroker | None,
        session_id: str,
    ) -> None:
        if not isinstance(manager, PlanManager):
            raise TypeError("manager must be PlanManager")
        if broker is not None and not isinstance(broker, InteractionBroker):
            raise TypeError("broker must be InteractionBroker or None")
        if not isinstance(session_id, str) or not session_id:
            raise TypeError("session_id must be a non-empty string")
        if broker is not None and broker.session_id != session_id:
            raise ValueError("broker must belong to the plan session")
        self.manager = manager
        self.broker = broker
        self.session_id = session_id

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        if not self.manager.has_plan or self.manager.structure_version < 1:
            raise ToolExecutionError(
                "invalid_plan",
                "a valid plan is required before submission",
            )
        if self.broker is None:
            raise ToolExecutionError(
                "interaction_unavailable",
                "plan approval requires an interaction broker",
            )
        version = self.manager.structure_version
        request = InteractionRequest.new(
            session_id=self.session_id,
            kind=InteractionKind.PLAN_APPROVAL,
            body=_render_plan_for_approval(self.manager),
            options=["approve", "modify", "deny", "cancel"],
        )
        decision = self.broker.request(request)
        if decision.choice == "cancel":
            raise ToolExecutionError(
                "interaction_cancelled",
                "plan approval was cancelled",
            )
        if decision.choice == "approve":
            self.manager.approve(version)
            approved = True
            feedback = None
        else:
            approved = False
            feedback = decision.response
            if decision.choice == "modify" and feedback is None:
                raise ToolExecutionError(
                    "invalid_interaction",
                    "plan modification requires feedback",
                )
        return ToolOutcome(
            data={
                "approved": approved,
                "version": version,
                "feedback": feedback,
            }
        )


class AskUserTool:
    spec = ToolSpec(
        name="ask_user",
        description=(
            "Ask the user one blocking question and return the durable answer. Use the "
            "user's language. For a bounded choice, provide two to four concise options."
        ),
        parameters={
            "type": "object",
            "properties": {
                "question": {"type": "string", "minLength": 1},
                "options": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                },
            },
            "required": ["question"],
            "additionalProperties": False,
        },
    )

    def __init__(
        self,
        broker: InteractionBroker | None,
        session_id: str,
    ) -> None:
        if broker is not None and not isinstance(broker, InteractionBroker):
            raise TypeError("broker must be InteractionBroker or None")
        if not isinstance(session_id, str) or not session_id:
            raise TypeError("session_id must be a non-empty string")
        if broker is not None and broker.session_id != session_id:
            raise ValueError("broker must belong to the interaction session")
        self.broker = broker
        self.session_id = session_id

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        if self.broker is None:
            raise ToolExecutionError(
                "interaction_unavailable",
                "ask_user requires an interaction broker",
            )
        options_value = arguments.get("options", [])
        assert isinstance(options_value, list)
        request = InteractionRequest.new(
            session_id=self.session_id,
            kind=InteractionKind.ASK_USER,
            body=str(arguments["question"]),
            options=[str(option) for option in options_value],
        )
        decision = self.broker.request(request)
        if decision.choice == "cancel":
            raise ToolExecutionError(
                "interaction_cancelled",
                "user question was cancelled",
            )
        return ToolOutcome(
            data={
                "request_id": request.request_id,
                "choice": decision.choice,
                "response": decision.response,
            }
        )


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


def _render_plan_for_approval(manager: PlanManager) -> str:
    lines = [f"计划版本：{manager.structure_version}", "是否批准以下计划？"]
    for index, item in enumerate(manager.items, start=1):
        lines.append(f"{index}. {item.description} — {item.verification}")
    return "\n".join(lines)
