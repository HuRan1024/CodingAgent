import json
from uuid import UUID

import pytest

from coding_agent.interaction.port import InteractionPort
from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    InteractionRequest,
    PermissionDecision,
    PermissionMode,
)
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.persistence.types import (
    ContextCheckpoint,
    ProjectMetadata,
    SessionMetadata,
    SessionProjectMismatch,
    WorkspaceBinding,
    require_session_project,
)


def test_project_and_session_metadata_round_trip() -> None:
    workspace = WorkspaceBinding(kind="shared", root="/tmp/project")
    project = ProjectMetadata(project_id="project-a", workspace=workspace)
    session = SessionMetadata.new(project_id=project.project_id, workspace=workspace)

    json.dumps({"project": project.to_dict(), "session": session.to_dict()})

    assert ProjectMetadata.from_dict(project.to_dict()) == project
    assert SessionMetadata.from_dict(session.to_dict()) == session
    assert str(UUID(session.session_id)) == session.session_id


def test_workspace_binding_currently_accepts_only_shared() -> None:
    with pytest.raises(ValueError, match="kind"):
        WorkspaceBinding(kind="git_worktree", root="/tmp/project-worktree")


def test_session_metadata_rejects_project_rebinding() -> None:
    metadata = SessionMetadata.new(
        project_id="project-a",
        workspace=WorkspaceBinding(kind="shared", root="/tmp/project"),
    )
    payload = metadata.to_dict()
    payload["project_id"] = "project-b"

    with pytest.raises(SessionProjectMismatch, match="project"):
        require_session_project(SessionMetadata.from_dict(payload), "project-a")


def test_session_metadata_preserves_title_and_archive_state() -> None:
    metadata = SessionMetadata.new(
        project_id="project-a",
        workspace=WorkspaceBinding(kind="shared", root="/tmp/project"),
        title="Inspect parser behavior",
    )
    payload = metadata.to_dict()
    payload["archived"] = True

    restored = SessionMetadata.from_dict(payload)

    assert restored.title == "Inspect parser behavior"
    assert restored.archived is True


@pytest.mark.parametrize(
    ("title", "archived"),
    [("  ", False), (None, 1)],
)
def test_session_metadata_rejects_invalid_lifecycle_fields(title, archived) -> None:
    with pytest.raises((TypeError, ValueError)):
        SessionMetadata(
            session_id="12345678-1234-5678-1234-567812345678",
            project_id="project-a",
            workspace=WorkspaceBinding(kind="shared", root="/tmp/project"),
            title=title,
            archived=archived,
        )


def test_context_checkpoint_round_trip_preserves_summarized_event_range() -> None:
    checkpoint = ContextCheckpoint.new(
        session_id="12345678-1234-5678-1234-567812345678",
        start_sequence=2,
        end_sequence=7,
        summary="The user requested a parser fix and the failing test was identified.",
    )

    assert ContextCheckpoint.from_dict(checkpoint.to_dict()) == checkpoint
    assert checkpoint.start_sequence == 2
    assert checkpoint.end_sequence == 7


@pytest.mark.parametrize(
    "factory",
    [
        lambda: ContextCheckpoint.new(
            session_id="12345678-1234-5678-1234-567812345678",
            start_sequence=0,
            end_sequence=1,
            summary="summary",
        ),
        lambda: ContextCheckpoint.new(
            session_id="12345678-1234-5678-1234-567812345678",
            start_sequence=3,
            end_sequence=2,
            summary="summary",
        ),
    ],
)
def test_context_checkpoint_rejects_invalid_event_range(factory) -> None:
    with pytest.raises(ValueError, match="sequence"):
        factory()


@pytest.mark.parametrize("value", ["plan", "ask", "accept_edits"])
def test_permission_mode_accepts_only_confirmed_modes(value: str) -> None:
    assert PermissionMode(value).value == value


def test_permission_and_interaction_types_round_trip_without_opaque_state() -> None:
    request = InteractionRequest.new(
        session_id="12345678-1234-5678-1234-567812345678",
        kind=InteractionKind.PERMISSION,
        body="Allow writing src/parser.py?",
        options=[PermissionDecision.ALLOW_ONCE.value, PermissionDecision.DENY.value],
    )
    decision = InteractionDecision(
        request_id=request.request_id,
        choice=PermissionDecision.ALLOW_ONCE.value,
    )

    json.dumps({"request": request.to_dict(), "decision": decision.to_dict()})

    assert InteractionRequest.from_dict(request.to_dict()) == request
    assert InteractionDecision.from_dict(decision.to_dict()) == decision
    assert str(UUID(request.request_id)) == request.request_id


def test_interaction_request_isolated_from_mutable_options() -> None:
    options = ["yes", "no"]
    request = InteractionRequest.new(
        session_id="12345678-1234-5678-1234-567812345678",
        kind=InteractionKind.ASK_USER,
        body="Choose a parser mode",
        options=options,
    )

    options.append("unexpected")
    payload = request.to_dict()
    payload["options"].append("also-unexpected")  # type: ignore[union-attr]

    assert request.options == ["yes", "no"]


class _RecordingInteractionPort:
    def __init__(self) -> None:
        self.events: list[AgentEvent] = []

    def show_event(self, event: AgentEvent) -> None:
        self.events.append(event)

    def request(self, request: InteractionRequest) -> InteractionDecision:
        return InteractionDecision(request_id=request.request_id, choice="answer", response="42")


def test_interaction_port_is_ui_framework_independent_protocol() -> None:
    port = _RecordingInteractionPort()
    event = AgentEvent.now(EventKind.TASK_STARTED, session_id=None)
    request = InteractionRequest.new(
        session_id="12345678-1234-5678-1234-567812345678",
        kind=InteractionKind.ASK_USER,
        body="What is the answer?",
    )

    assert isinstance(port, InteractionPort)
    port.show_event(event)
    decision = port.request(request)

    assert port.events == [event]
    assert decision.response == "42"


def test_iteration2_types_reject_unknown_serialized_fields() -> None:
    payload = WorkspaceBinding(kind="shared", root="/tmp/project").to_dict()
    payload["api_key"] = "must-not-enter-core-types"

    with pytest.raises(TypeError, match="unknown keys"):
        WorkspaceBinding.from_dict(payload)
