import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

import coding_agent.cli as cli_module
from coding_agent.agent.controller import AgentController, TaskReport
from coding_agent.agent.termination import TerminationReason
from coding_agent.cancellation import CancellationToken
from coding_agent.cli import InteractiveSession
from coding_agent.models.base import ModelProviderError
from coding_agent.models.fake import FakeModelProvider
from coding_agent.models.streaming import ModelStreamEvent, text_delta
from coding_agent.models.types import Message, MessageRole, ModelResponse, UsageInfo
from coding_agent.persistence.store import SessionStore
from coding_agent.persistence.types import SessionProjectMismatch
from coding_agent.session import SessionState
from coding_agent.tools.base import ToolContext
from coding_agent.tools.registry import ToolRegistry, ToolRuntime


def _response(content: str) -> ModelResponse:
    return ModelResponse(
        message=Message(role=MessageRole.ASSISTANT, content=content),
        finish_reason="stop",
        usage=UsageInfo(),
    )


def _controller(
    workspace: Path,
    state: SessionState,
    provider: object,
) -> AgentController:
    return AgentController(
        provider=provider,  # type: ignore[arg-type]
        runtime=ToolRuntime(ToolRegistry(), ToolContext.new(workspace)),
        state=state,
    )


class FailingStreamProvider:
    def stream(
        self,
        messages,
        tools,
        cancellation_token: CancellationToken,
    ) -> Iterator[ModelStreamEvent]:
        yield text_delta("partial draft")
        raise ModelProviderError("connection_error", retryable=True)


class StateBoundController:
    def __init__(self, state: SessionState) -> None:
        self.state = state

    def run_task(self, task: str) -> TaskReport:
        return TaskReport(
            stop_reason=TerminationReason.ASSISTANT_RESPONSE,
            iterations=0,
            final_text=task,
        )


def test_normal_session_exit_can_restore_complete_assistant_message(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create()
    session = InteractiveSession(
        controller=_controller(workspace, created.state, FakeModelProvider([_response("done")])),
        state=created.state,
        session_store=store,
        input_fn=lambda _: "/exit",
        output_fn=lambda _: None,
    )

    report = session.run_task("inspect")
    restored = SessionStore(workspace, state_root=tmp_path / "state").resume(
        created.state.session_id
    )

    assert report.final_text == "done"
    assert [message.content for message in restored.state.messages] == ["inspect", "done"]
    assert restored.metadata.title == "inspect"


def test_stream_failure_recovery_never_contains_partial_assistant_draft(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create()
    session = InteractiveSession(
        controller=_controller(workspace, created.state, FailingStreamProvider()),
        state=created.state,
        session_store=store,
        input_fn=lambda _: "/exit",
        output_fn=lambda _: None,
    )

    report = session.run_task("fail stream")
    restored = store.resume(created.state.session_id)

    assert report.stop_reason is TerminationReason.MODEL_FAILURE
    assert [message.role for message in restored.state.messages] == [MessageRole.USER]
    assert all(
        "partial draft" not in (message.content or "") for message in restored.state.messages
    )


def test_two_sessions_in_one_project_restore_independent_history(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    first = store.create(title="First")
    second = store.create(title="Second")
    first.state.messages.append(Message(role=MessageRole.USER, content="first history"))
    second.state.messages.append(Message(role=MessageRole.USER, content="second history"))
    store.snapshot(first.state)
    store.snapshot(second.state)

    first_restored = store.resume(first.state.session_id)
    second_restored = store.resume(second.state.session_id)

    assert [message.content for message in first_restored.state.messages] == ["first history"]
    assert [message.content for message in second_restored.state.messages] == ["second history"]
    assert first_restored.metadata.session_id != second_restored.metadata.session_id


def test_session_cannot_be_resumed_from_another_project(tmp_path: Path) -> None:
    first_workspace = tmp_path / "first-project"
    second_workspace = tmp_path / "second-project"
    first_workspace.mkdir()
    second_workspace.mkdir()
    state_root = tmp_path / "state"
    first_store = SessionStore(first_workspace, state_root=state_root)
    second_store = SessionStore(second_workspace, state_root=state_root)
    created = first_store.create()
    shutil.copytree(
        first_store.session_directory(created.state.session_id),
        second_store.session_directory(created.state.session_id),
    )

    with pytest.raises(SessionProjectMismatch):
        second_store.resume(created.state.session_id)


def test_interactive_session_commands_switch_and_manage_persisted_sessions(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    first = store.create(title="First")
    output: list[str] = []
    session = InteractiveSession(
        controller=StateBoundController(first.state),  # type: ignore[arg-type]
        state=first.state,
        session_store=store,
        controller_factory=StateBoundController,  # type: ignore[arg-type]
        input_fn=lambda _: "/exit",
        output_fn=output.append,
    )

    assert session.handle_command("/rename Renamed") is True
    assert session.handle_command("/status") is True
    assert session.handle_command("/sessions") is True
    assert session.handle_command("/new") is True
    second_id = session.state.session_id
    assert second_id != first.state.session_id
    assert session.handle_command(f"/resume {first.state.session_id}") is True
    assert session.state.session_id == first.state.session_id
    assert session.handle_command("/archive") is True
    assert session.handle_command("/clear") is True

    text = "\n".join(output)
    assert "Renamed" in text
    assert first.state.session_id in text
    assert store.resume(first.state.session_id).metadata.archived is True
    assert store.session_directory(second_id).is_dir()


@pytest.mark.parametrize("mode", ["new", "resume", "continue"])
def test_plain_cli_session_flags_use_the_same_project_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    xdg_root = tmp_path / "xdg"
    store = SessionStore(workspace, state_root=xdg_root / "coding-agent")
    existing = store.create(title="Existing")
    monkeypatch.setenv("XDG_STATE_HOME", str(xdg_root))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    observed: dict[str, str] = {}

    def provider_from_config(config, *, event_sink):
        return FakeModelProvider([])

    def run_without_input(session: InteractiveSession) -> int:
        observed["session_id"] = session.state.session_id
        return 0

    monkeypatch.setattr(
        cli_module.DeepSeekProvider,
        "from_config",
        staticmethod(provider_from_config),
    )
    monkeypatch.setattr(cli_module.InteractiveSession, "run", run_without_input)
    if mode == "new":
        arguments = [str(workspace), "--new"]
    elif mode == "resume":
        arguments = [str(workspace), "--resume", existing.state.session_id]
    else:
        arguments = [str(workspace), "--continue"]

    assert cli_module.main(arguments) == 0
    if mode == "new":
        assert observed["session_id"] != existing.state.session_id
    else:
        assert observed["session_id"] == existing.state.session_id
