from collections.abc import Mapping
from pathlib import Path

import pytest

import coding_agent.cli as cli_module
import coding_agent.config as config_module
from coding_agent.agent.controller import AgentController, TaskReport
from coding_agent.agent.termination import TerminationReason
from coding_agent.application.runner import ApplicationRunner
from coding_agent.cancellation import CancellationToken
from coding_agent.cli import InteractiveSession
from coding_agent.context.manager import ConversationManager
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import InteractionKind, InteractionRequest
from coding_agent.models.fake import FakeModelProvider
from coding_agent.models.streaming import reasoning_delta, text_delta
from coding_agent.models.types import (
    AgentPhase,
    JsonValue,
    Message,
    MessageRole,
    ModelResponse,
    PlanItem,
    PlanStatus,
    ToolCall,
    UsageInfo,
)
from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.persistence.store import SessionStore
from coding_agent.session import SessionState, TaskSummary
from coding_agent.tools.base import ToolContext, ToolOutcome, ToolSpec
from coding_agent.tools.registry import ToolRegistry, ToolRuntime


class EchoTool:
    spec = ToolSpec(
        name="echo",
        description="Echo a value",
        parameters={
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    )

    def run(
        self,
        arguments: Mapping[str, JsonValue],
        context: ToolContext,
    ) -> ToolOutcome:
        return ToolOutcome(data={"echo": arguments["value"]})


class RecordingController:
    def __init__(self) -> None:
        self.tasks: list[str] = []

    def run_task(self, task: str) -> TaskReport:
        self.tasks.append(task)
        return TaskReport(
            stop_reason=TerminationReason.ASSISTANT_RESPONSE,
            iterations=1,
            final_text=f"response: {task}",
        )


class InteractiveController:
    event_sink = None

    def __init__(self, broker: InteractionBroker) -> None:
        self.broker = broker
        self.token: CancellationToken | None = None

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.token = token

    def run_task(self, task: str) -> TaskReport:
        assert self.event_sink is not None
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.MODEL_STREAM_EVENT,
                session_id=None,
                data=text_delta("working").to_dict(),
            )
        )
        request = InteractionRequest.new(
            session_id=self.broker.session_id,
            kind=InteractionKind.ASK_USER,
            body="Choose one",
            options=["yes", "no"],
        )
        decision = self.broker.request(request)
        return TaskReport(
            stop_reason=TerminationReason.ASSISTANT_RESPONSE,
            iterations=1,
            final_text=decision.choice,
        )


class StreamingController:
    event_sink = None

    def bind_cancellation_token(self, token: CancellationToken) -> None:
        self.token = token

    def run_task(self, task: str) -> TaskReport:
        assert self.event_sink is not None
        self.event_sink.emit(
            AgentEvent.now(
                EventKind.MODEL_STREAM_EVENT,
                session_id=None,
                data=text_delta("streamed answer").to_dict(),
            )
        )
        return TaskReport(
            stop_reason=TerminationReason.ASSISTANT_RESPONSE,
            iterations=1,
            final_text="streamed answer",
        )


class ScriptedInput:
    def __init__(self, values: list[str | BaseException]) -> None:
        self._values = iter(values)

    def __call__(self, prompt: str) -> str:
        value = next(self._values)
        if isinstance(value, BaseException):
            raise value
        return value


def _response(message: Message) -> ModelResponse:
    return ModelResponse(
        message=message,
        finish_reason="tool_calls" if message.tool_calls else "stop",
        usage=UsageInfo(),
    )


def _plan_call() -> ToolCall:
    return ToolCall(
        id="plan-1",
        name="update_plan",
        arguments={
            "items": [
                {
                    "id": "inspect",
                    "description": "Inspect the requested behavior",
                    "status": "in_progress",
                    "verification": "Review the observation",
                }
            ]
        },
    )


def test_interactive_session_reuses_core_state_with_summary_only_context(
    tmp_path,
) -> None:
    raw_observation = "raw-first-task-observation-should-not-be-replayed"
    provider = FakeModelProvider(
        [
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[_plan_call()],
                )
            ),
            _response(
                Message(
                    role=MessageRole.ASSISTANT,
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id="echo-1",
                            name="echo",
                            arguments={"value": raw_observation},
                        )
                    ],
                )
            ),
            _response(Message(role=MessageRole.ASSISTANT, content="first result")),
            _response(Message(role=MessageRole.ASSISTANT, content="second result")),
        ]
    )
    registry = ToolRegistry()
    registry.register(EchoTool())
    state = SessionState.new(tmp_path)
    controller = AgentController(
        provider=provider,
        runtime=ToolRuntime(registry, ToolContext.new(tmp_path)),
        state=state,
        conversation_manager=ConversationManager(max_context_chars=5_000),
    )
    session = InteractiveSession(
        controller=controller,
        state=state,
        input_fn=lambda _: "/exit",
        output_fn=lambda _: None,
    )

    first = session.run_task("first request")
    second = session.run_task("second request")

    assert first.final_text == "first result"
    assert second.final_text == "second result"
    second_context = provider.requests[3].messages
    context_text = "\n".join(message.content or "" for message in second_context)
    assert "first result" in context_text
    assert raw_observation not in context_text
    assert len(state.task_summaries) == 2


def test_help_clear_and_exit_commands_reset_only_session_contents(tmp_path) -> None:
    state = SessionState.new(tmp_path)
    state.messages.append(Message(role=MessageRole.USER, content="old task"))
    state.task_summaries.append(TaskSummary(user_request="old task", result="done"))
    state.current_plan.append(
        PlanItem(
            id="old",
            description="Old step",
            status=PlanStatus.BLOCKED,
            verification="None",
        )
    )
    state.phase = AgentPhase.FAILED
    state.iteration_count = 3
    state.consecutive_error_count = 2
    state.context_statistics = {"estimated_chars": 100}
    state.active_task_start_index = 0
    original_id = state.session_id
    original_root = state.workspace_root
    output: list[str] = []
    session = InteractiveSession(
        controller=RecordingController(),
        state=state,
        input_fn=lambda _: "/exit",
        output_fn=output.append,
    )

    assert session.handle_command("/help") is True
    assert "/help" in "\n".join(output)
    assert "/clear" in "\n".join(output)
    assert "/exit" in "\n".join(output)
    assert session.handle_command("/clear") is True
    assert state.session_id == original_id
    assert state.workspace_root == original_root
    assert state.messages == []
    assert state.task_summaries == []
    assert state.current_plan == []
    assert state.iteration_count == 0
    assert state.consecutive_error_count == 0
    assert state.context_statistics == {}
    assert state.active_task_start_index is None
    assert session.handle_command("/exit") is False


def test_blank_input_does_not_call_controller(tmp_path) -> None:
    controller = RecordingController()
    session = InteractiveSession(
        controller=controller,
        state=SessionState.new(tmp_path),
        input_fn=ScriptedInput(["   ", "/exit"]),
        output_fn=lambda _: None,
    )

    assert session.run() == 0
    assert controller.tasks == []


def test_eof_exits_successfully_without_creating_a_task(tmp_path) -> None:
    controller = RecordingController()
    session = InteractiveSession(
        controller=controller,
        state=SessionState.new(tmp_path),
        input_fn=ScriptedInput([EOFError()]),
        output_fn=lambda _: None,
    )

    assert session.run() == 0
    assert controller.tasks == []


def test_input_keyboard_interrupt_cancels_input_and_continues(tmp_path) -> None:
    controller = RecordingController()
    output: list[str] = []
    session = InteractiveSession(
        controller=controller,
        state=SessionState.new(tmp_path),
        input_fn=ScriptedInput([KeyboardInterrupt(), "/exit"]),
        output_fn=output.append,
    )

    assert session.run() == 0
    assert controller.tasks == []
    assert any("cancel" in line.lower() for line in output)


def test_interactive_session_uses_runner_for_stream_and_line_interaction(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    recovery = store.create()
    broker = InteractionBroker(
        store.journal(recovery.state.session_id),
        session_id=recovery.state.session_id,
    )
    runner = ApplicationRunner(
        controller=InteractiveController(broker),
        state=recovery.state,
        session_store=store,
        interaction_broker=broker,
    )
    output: list[str] = []
    session = InteractiveSession(
        controller=runner,  # type: ignore[arg-type]
        state=recovery.state,
        session_store=store,
        input_fn=ScriptedInput(["yes"]),
        output_fn=output.append,
    )

    report = session.run_task("ask")

    assert report.final_text == "yes"
    assert "working" in output
    assert any("Choose one" in line for line in output)


def test_interactive_session_does_not_repeat_fully_streamed_final_text(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    recovery = store.create()
    broker = InteractionBroker(
        store.journal(recovery.state.session_id),
        session_id=recovery.state.session_id,
    )
    runner = ApplicationRunner(
        controller=StreamingController(),
        state=recovery.state,
        session_store=store,
        interaction_broker=broker,
    )
    output: list[str] = []
    session = InteractiveSession(
        controller=runner,  # type: ignore[arg-type]
        state=recovery.state,
        session_store=store,
        output_fn=output.append,
    )

    session.run_task("stream")

    assert output == ["streamed answer"]


def test_default_plain_output_keeps_text_deltas_on_one_line(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    state = SessionState.new(tmp_path)
    session = InteractiveSession(
        controller=RecordingController(),  # type: ignore[arg-type]
        state=state,
    )

    for delta in ("I", "'ll", " continue."):
        session.show_event(
            AgentEvent.now(
                EventKind.MODEL_STREAM_EVENT,
                session_id=state.session_id,
                data=text_delta(delta).to_dict(),
            )
        )
    session.show_event(
        AgentEvent.now(
            EventKind.MODEL_CALL_COMPLETED,
            session_id=state.session_id,
            data={},
        )
    )

    assert capsys.readouterr().out == "I'll continue.\n"


def test_plain_output_hides_raw_reasoning_and_shows_one_chinese_status(tmp_path: Path) -> None:
    state = SessionState.new(tmp_path)
    output: list[str] = []
    session = InteractiveSession(
        controller=RecordingController(),  # type: ignore[arg-type]
        state=state,
        output_fn=output.append,
    )
    session.show_event(AgentEvent.now(EventKind.MODEL_CALL_STARTED, session_id=state.session_id))
    for delta in ("First inspect the files.", "Then choose the implementation."):
        session.show_event(
            AgentEvent.now(
                EventKind.MODEL_STREAM_EVENT,
                session_id=state.session_id,
                data=reasoning_delta(delta).to_dict(),
            )
        )

    assert output == ["正在分析任务与下一步操作…"]


def test_plain_output_explains_incomplete_stream_retry_without_internal_noise(
    tmp_path: Path,
) -> None:
    state = SessionState.new(tmp_path)
    output: list[str] = []
    session = InteractiveSession(
        controller=RecordingController(),  # type: ignore[arg-type]
        state=state,
        output_fn=output.append,
    )
    session.show_event(
        AgentEvent.now(
            EventKind.MODEL_STREAM_EVENT,
            session_id=state.session_id,
            data=text_delta("discarded draft").to_dict(),
        )
    )

    session.show_event(
        AgentEvent.now(
            EventKind.MODEL_RETRY,
            session_id=state.session_id,
            data={
                "attempt": 1,
                "next_attempt": 2,
                "max_attempts": 2,
                "error_type": "incomplete_stream",
            },
        )
    )

    assert output == [
        "discarded draft",
        "Model response was incomplete; retrying (1/1).",
    ]
    assert session._streamed_text_parts == []


def test_main_without_workspace_uses_current_directory_and_project_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "target-project"
    workspace.mkdir()
    agent_root = tmp_path / "coding-agent"
    agent_root.mkdir()
    env_file = agent_root / ".env"
    env_file.write_text(
        "DEEPSEEK_API_KEY=project-file-key\nDEEPSEEK_MODEL=file-model\n",
        encoding="utf-8",
    )
    for name in (
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "DEEPSEEK_MODEL",
        "CODING_AGENT_MAX_ITERATIONS",
        "CODING_AGENT_COMMAND_TIMEOUT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config_module, "PROJECT_ENV_FILE", env_file)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.chdir(workspace)
    observed: dict[str, object] = {}

    def provider_from_config(config, *, event_sink):
        observed["config"] = config
        return FakeModelProvider([])

    def run_without_input(session: InteractiveSession) -> int:
        observed["workspace"] = session.state.workspace_root
        observed["uses_runner"] = isinstance(session.controller, ApplicationRunner)
        return 0

    monkeypatch.setattr(
        cli_module.DeepSeekProvider,
        "from_config",
        staticmethod(provider_from_config),
    )
    monkeypatch.setattr(cli_module.InteractiveSession, "run", run_without_input)

    exit_code = cli_module.main([])

    assert exit_code == 0
    assert observed["workspace"] == str(workspace.resolve())
    assert observed["uses_runner"] is True
    config = observed["config"]
    assert config.api_key == "project-file-key"
    assert config.model == "file-model"


def test_main_interactive_terminal_defaults_to_tui_without_auto_resuming_history(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = SessionStore(workspace)
    existing = store.create(title="Existing")
    observed: dict[str, object] = {}

    monkeypatch.setattr(cli_module, "_is_interactive_terminal", lambda: True)
    monkeypatch.setattr(cli_module, "_textual_available", lambda: True)

    def launch(**kwargs) -> int:
        observed.update(kwargs)
        return 17

    monkeypatch.setattr(cli_module, "_launch_tui", launch)

    exit_code = cli_module.main([str(workspace)])

    assert exit_code == 17
    assert observed["initial_state"] is None
    assert existing.state.session_id in {
        item.session_id for item in observed["session_store"].list()
    }


def test_main_explicit_tui_rejects_non_terminal_with_clear_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    monkeypatch.setattr(cli_module, "_is_interactive_terminal", lambda: False)
    monkeypatch.setattr(cli_module, "_textual_available", lambda: True)

    exit_code = cli_module.main([str(workspace), "--tui"])

    assert exit_code == 2
    assert "interactive terminal" in capsys.readouterr().err
