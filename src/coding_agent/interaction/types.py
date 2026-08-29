"""Strict, UI-independent permission and interaction types."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID, uuid4

from coding_agent.models.types import (
    JsonValue,
    _coerce_enum,
    _require_exact_keys,
    _require_mapping,
    _require_nonempty_string,
)


def _require_uuid(value: object, name: str) -> str:
    normalized = _require_nonempty_string(value, name)
    try:
        parsed = UUID(normalized)
    except ValueError as exc:
        raise ValueError(f"{name} must be a UUID") from exc
    if str(parsed) != normalized:
        raise ValueError(f"{name} must use canonical UUID form")
    return normalized


def _require_options(value: object) -> list[str]:
    if not isinstance(value, list):
        raise TypeError("InteractionRequest.options must be a list")
    normalized = [
        _require_nonempty_string(option, "InteractionRequest.options item") for option in value
    ]
    if len(set(normalized)) != len(normalized):
        raise ValueError("InteractionRequest.options must be unique")
    return normalized


class PermissionMode(StrEnum):
    PLAN = "plan"
    ASK = "ask"
    ACCEPT_EDITS = "accept_edits"


class PermissionDecision(StrEnum):
    ALLOW_ONCE = "allow_once"
    ALLOW_FOR_RUN = "allow_for_run"
    DENY = "deny"


class InteractionKind(StrEnum):
    PERMISSION = "permission"
    PLAN_APPROVAL = "plan_approval"
    ASK_USER = "ask_user"


@dataclass(slots=True)
class InteractionRequest:
    request_id: str
    session_id: str
    kind: InteractionKind
    body: str
    options: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.request_id = _require_uuid(self.request_id, "InteractionRequest.request_id")
        self.session_id = _require_uuid(self.session_id, "InteractionRequest.session_id")
        self.kind = _coerce_enum(self.kind, InteractionKind, "InteractionRequest.kind")
        self.body = _require_nonempty_string(self.body, "InteractionRequest.body")
        self.options = _require_options(self.options)

    @classmethod
    def new(
        cls,
        *,
        session_id: str,
        kind: InteractionKind,
        body: str,
        options: list[str] | None = None,
    ) -> InteractionRequest:
        return cls(
            request_id=str(uuid4()),
            session_id=session_id,
            kind=kind,
            body=body,
            options=[] if options is None else list(options),
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "request_id": self.request_id,
            "session_id": self.session_id,
            "kind": self.kind.value,
            "body": self.body,
            "options": list(self.options),
        }

    @classmethod
    def from_dict(cls, value: object) -> InteractionRequest:
        mapping = _require_mapping(value, "InteractionRequest")
        _require_exact_keys(
            mapping,
            {"request_id", "session_id", "kind", "body", "options"},
            "InteractionRequest",
        )
        return cls(
            request_id=mapping["request_id"],
            session_id=mapping["session_id"],
            kind=mapping["kind"],
            body=mapping["body"],
            options=mapping["options"],
        )


@dataclass(slots=True)
class InteractionDecision:
    request_id: str
    choice: str
    response: str | None = None

    def __post_init__(self) -> None:
        self.request_id = _require_uuid(self.request_id, "InteractionDecision.request_id")
        self.choice = _require_nonempty_string(self.choice, "InteractionDecision.choice")
        if self.response is not None:
            self.response = _require_nonempty_string(self.response, "InteractionDecision.response")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "request_id": self.request_id,
            "choice": self.choice,
            "response": self.response,
        }

    @classmethod
    def from_dict(cls, value: object) -> InteractionDecision:
        mapping = _require_mapping(value, "InteractionDecision")
        _require_exact_keys(
            mapping,
            {"request_id", "choice", "response"},
            "InteractionDecision",
        )
        return cls(
            request_id=mapping["request_id"],
            choice=mapping["choice"],
            response=mapping["response"],
        )
