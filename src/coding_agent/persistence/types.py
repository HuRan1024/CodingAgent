"""Strict project, session, workspace, and checkpoint metadata types."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID, uuid4

from coding_agent.models.types import (
    JsonValue,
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


def _require_positive_sequence(value: object, name: str) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if value < 1:
        raise ValueError(f"{name} must be a positive sequence number")
    return value


@dataclass(slots=True)
class WorkspaceBinding:
    kind: str
    root: str

    def __post_init__(self) -> None:
        self.kind = _require_nonempty_string(self.kind, "WorkspaceBinding.kind")
        if self.kind != "shared":
            raise ValueError("WorkspaceBinding.kind must be shared")
        self.root = _require_nonempty_string(self.root, "WorkspaceBinding.root")

    def to_dict(self) -> dict[str, JsonValue]:
        return {"kind": self.kind, "root": self.root}

    @classmethod
    def from_dict(cls, value: object) -> WorkspaceBinding:
        mapping = _require_mapping(value, "WorkspaceBinding")
        _require_exact_keys(mapping, {"kind", "root"}, "WorkspaceBinding")
        return cls(kind=mapping["kind"], root=mapping["root"])


@dataclass(slots=True)
class ProjectMetadata:
    project_id: str
    workspace: WorkspaceBinding

    def __post_init__(self) -> None:
        self.project_id = _require_nonempty_string(self.project_id, "ProjectMetadata.project_id")
        if not isinstance(self.workspace, WorkspaceBinding):
            raise TypeError("ProjectMetadata.workspace must be WorkspaceBinding")

    def to_dict(self) -> dict[str, JsonValue]:
        return {"project_id": self.project_id, "workspace": self.workspace.to_dict()}

    @classmethod
    def from_dict(cls, value: object) -> ProjectMetadata:
        mapping = _require_mapping(value, "ProjectMetadata")
        _require_exact_keys(mapping, {"project_id", "workspace"}, "ProjectMetadata")
        return cls(
            project_id=mapping["project_id"],
            workspace=WorkspaceBinding.from_dict(mapping["workspace"]),
        )


@dataclass(slots=True)
class SessionMetadata:
    session_id: str
    project_id: str
    workspace: WorkspaceBinding
    title: str | None = None
    archived: bool = False

    def __post_init__(self) -> None:
        self.session_id = _require_uuid(self.session_id, "SessionMetadata.session_id")
        self.project_id = _require_nonempty_string(self.project_id, "SessionMetadata.project_id")
        if not isinstance(self.workspace, WorkspaceBinding):
            raise TypeError("SessionMetadata.workspace must be WorkspaceBinding")
        if self.title is not None:
            self.title = _require_nonempty_string(self.title, "SessionMetadata.title")
        if type(self.archived) is not bool:
            raise TypeError("SessionMetadata.archived must be a boolean")

    @classmethod
    def new(
        cls,
        *,
        project_id: str,
        workspace: WorkspaceBinding,
        title: str | None = None,
    ) -> SessionMetadata:
        return cls(
            session_id=str(uuid4()),
            project_id=project_id,
            workspace=workspace,
            title=title,
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "session_id": self.session_id,
            "project_id": self.project_id,
            "workspace": self.workspace.to_dict(),
            "title": self.title,
            "archived": self.archived,
        }

    @classmethod
    def from_dict(cls, value: object) -> SessionMetadata:
        mapping = _require_mapping(value, "SessionMetadata")
        _require_exact_keys(
            mapping,
            {"session_id", "project_id", "workspace", "title", "archived"},
            "SessionMetadata",
        )
        return cls(
            session_id=mapping["session_id"],
            project_id=mapping["project_id"],
            workspace=WorkspaceBinding.from_dict(mapping["workspace"]),
            title=mapping["title"],
            archived=mapping["archived"],
        )


class SessionProjectMismatch(ValueError):
    """Raised when a persisted session is resumed under another project."""


def require_session_project(metadata: SessionMetadata, expected_project_id: str) -> SessionMetadata:
    if not isinstance(metadata, SessionMetadata):
        raise TypeError("metadata must be SessionMetadata")
    expected = _require_nonempty_string(expected_project_id, "expected_project_id")
    if metadata.project_id != expected:
        raise SessionProjectMismatch(
            f"session project {metadata.project_id!r} does not match current project {expected!r}"
        )
    return metadata


@dataclass(slots=True)
class ContextCheckpoint:
    checkpoint_id: str
    session_id: str
    start_sequence: int
    end_sequence: int
    summary: str

    def __post_init__(self) -> None:
        self.checkpoint_id = _require_uuid(self.checkpoint_id, "ContextCheckpoint.checkpoint_id")
        self.session_id = _require_uuid(self.session_id, "ContextCheckpoint.session_id")
        self.start_sequence = _require_positive_sequence(
            self.start_sequence, "ContextCheckpoint.start_sequence"
        )
        self.end_sequence = _require_positive_sequence(
            self.end_sequence, "ContextCheckpoint.end_sequence"
        )
        if self.end_sequence < self.start_sequence:
            raise ValueError("ContextCheckpoint.end_sequence must not precede start_sequence")
        self.summary = _require_nonempty_string(self.summary, "ContextCheckpoint.summary")

    @classmethod
    def new(
        cls,
        *,
        session_id: str,
        start_sequence: int,
        end_sequence: int,
        summary: str,
    ) -> ContextCheckpoint:
        return cls(
            checkpoint_id=str(uuid4()),
            session_id=session_id,
            start_sequence=start_sequence,
            end_sequence=end_sequence,
            summary=summary,
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "checkpoint_id": self.checkpoint_id,
            "session_id": self.session_id,
            "start_sequence": self.start_sequence,
            "end_sequence": self.end_sequence,
            "summary": self.summary,
        }

    @classmethod
    def from_dict(cls, value: object) -> ContextCheckpoint:
        mapping = _require_mapping(value, "ContextCheckpoint")
        _require_exact_keys(
            mapping,
            {"checkpoint_id", "session_id", "start_sequence", "end_sequence", "summary"},
            "ContextCheckpoint",
        )
        return cls(
            checkpoint_id=mapping["checkpoint_id"],
            session_id=mapping["session_id"],
            start_sequence=mapping["start_sequence"],
            end_sequence=mapping["end_sequence"],
            summary=mapping["summary"],
        )
