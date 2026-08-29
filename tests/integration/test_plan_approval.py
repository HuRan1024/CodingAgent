import json
import threading
import time
from pathlib import Path

from coding_agent.agent.controller import AgentController
from coding_agent.agent.termination import TerminationReason
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.interaction.types import (
    InteractionDecision,
    InteractionKind,
    InteractionRequest,
    PermissionDecision,
    PermissionMode,
)
from coding_agent.models.fake import FakeModelProvider
from coding_agent.models.types import (
    AgentPhase,
    Message,
    MessageRole,
    ModelResponse,
    ToolCall,
    UsageInfo,
)
from coding_agent.permissions.gate import PermissionGate
from coding_agent.persistence.journal import SessionEventKind
from coding_agent.persistence.store import SessionStore
from coding_agent.tools.registry import create_default_runtime


def _tool_response(call_id: str, name: str, arguments: dict) -> ModelResponse:
    return ModelResponse(
        message=Message(
            role=MessageRole.ASSISTANT,
            content=None,
            tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)],
        ),
        finish_reason="tool_calls",
        usage=UsageInfo(),
    )


def _text_response(content: str) -> ModelResponse:
    return ModelResponse(
        message=Message(role=MessageRole.ASSISTANT, content=content),
        finish_reason="stop",
        usage=UsageInfo(),
    )


def _plan(description: str = "Write the requested file") -> dict:
    return {
        "items": [
            {
                "id": "write",
                "description": description,
                "status": "pending",
                "verification": "Read the resulting file",
            }
        ]
    }


def _permission_stack(
    store: SessionStore,
    session_id: str,
) -> tuple[InteractionBroker, PermissionGate]:
    broker = InteractionBroker(store.journal(session_id), session_id=session_id)
    return broker, PermissionGate(PermissionMode.PLAN, broker=broker)


def _respond_in_order(
    broker: InteractionBroker,
    state,
    decisions: list[tuple[InteractionKind, str, str | None]],
) -> tuple[threading.Thread, list[AgentPhase]]:
    observed_phases: list[AgentPhase] = []

    def respond() -> None:
        previous_request_id: str | None = None
        for expected_kind, choice, response in decisions:
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                request = broker.pending_request
                if request is not None and request.request_id != previous_request_id:
                    assert request.kind is expected_kind
                    observed_phases.append(state.phase)
                    broker.respond(
                        InteractionDecision(
                            request_id=request.request_id,
                            choice=choice,
                            response=response,
                        )
                    )
                    previous_request_id = request.request_id
                    break
                time.sleep(0.005)
            else:
                raise AssertionError("expected interaction request was not published")

    worker = threading.Thread(target=respond, daemon=True)
    worker.start()
    return worker, observed_phases


def _controller(
    workspace: Path,
    state,
    provider: FakeModelProvider,
    gate: PermissionGate,
) -> AgentController:
    return AgentController(
        provider=provider,
        runtime=create_default_runtime(workspace),
        state=state,
        permission_gate=gate,
    )


def test_approved_plan_enters_ask_mode_and_executes_one_approved_write(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create()
    broker, gate = _permission_stack(store, created.state.session_id)
    provider = FakeModelProvider(
        [
            _tool_response("plan-1", "update_plan", _plan()),
            _tool_response("submit-1", "submit_plan", {}),
            _tool_response(
                "write-1",
                "write_file",
                {"path": "approved.txt", "content": "approved"},
            ),
            _text_response("write complete"),
        ]
    )
    responder, phases = _respond_in_order(
        broker,
        created.state,
        [
            (InteractionKind.PLAN_APPROVAL, "approve", None),
            (InteractionKind.PERMISSION, PermissionDecision.ALLOW_ONCE.value, None),
        ],
    )

    report = _controller(workspace, created.state, provider, gate).run_task("write file")
    responder.join(timeout=2.0)

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert (workspace / "approved.txt").read_text(encoding="utf-8") == "approved"
    assert phases == [AgentPhase.WAITING_FOR_USER, AgentPhase.WAITING_FOR_USER]
    assert gate.effective_mode is PermissionMode.PLAN


def test_plan_modification_feedback_requires_revised_structure_and_reapproval(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create()
    broker, gate = _permission_stack(store, created.state.session_id)
    provider = FakeModelProvider(
        [
            _tool_response("plan-1", "update_plan", _plan()),
            _tool_response("submit-1", "submit_plan", {}),
            _tool_response("plan-2", "update_plan", _plan("Write and then inspect the file")),
            _tool_response("submit-2", "submit_plan", {}),
            _text_response("approved revised plan"),
        ]
    )
    responder, _ = _respond_in_order(
        broker,
        created.state,
        [
            (InteractionKind.PLAN_APPROVAL, "modify", "Add an inspection step"),
            (InteractionKind.PLAN_APPROVAL, "approve", None),
        ],
    )
    controller = _controller(workspace, created.state, provider, gate)

    report = controller.run_task("revise plan")
    responder.join(timeout=2.0)

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert controller.plan_manager.structure_version == 2
    assert controller.plan_manager.approved_version == 2
    tool_messages = [
        json.loads(message.content)
        for message in created.state.messages
        if message.role is MessageRole.TOOL and message.content is not None
    ]
    assert any(
        result["data"]
        == {
            "approved": False,
            "version": 1,
            "feedback": "Add an inspection step",
        }
        for result in tool_messages
    )


def test_rejected_plan_keeps_plan_permissions_and_blocks_write(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create()
    broker, gate = _permission_stack(store, created.state.session_id)
    provider = FakeModelProvider(
        [
            _tool_response("plan-1", "update_plan", _plan()),
            _tool_response("submit-1", "submit_plan", {}),
            _tool_response(
                "write-1",
                "write_file",
                {"path": "denied.txt", "content": "must not exist"},
            ),
            _text_response("stopped after rejection"),
        ]
    )
    responder, _ = _respond_in_order(
        broker,
        created.state,
        [(InteractionKind.PLAN_APPROVAL, "deny", None)],
    )

    report = _controller(workspace, created.state, provider, gate).run_task("reject plan")
    responder.join(timeout=2.0)

    assert report.stop_reason is TerminationReason.ASSISTANT_RESPONSE
    assert not (workspace / "denied.txt").exists()
    denied_result = json.loads(created.state.messages[-2].content)
    assert denied_result["error"]["type"] == "permission_denied"


def test_recovered_ask_user_request_returns_answer_without_model_replay(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    created = store.create()
    request = InteractionRequest.new(
        session_id=created.state.session_id,
        kind=InteractionKind.ASK_USER,
        body="Which file?",
        options=["README.md", "pyproject.toml"],
    )
    store.append_event(
        created.state.session_id,
        SessionEventKind.INTERACTION_REQUEST,
        {"request": request.to_dict()},
    )
    recovered = store.resume(created.state.session_id)
    assert recovered.pending_interaction is not None
    broker = InteractionBroker(
        store.journal(created.state.session_id),
        session_id=created.state.session_id,
        pending_request=recovered.pending_interaction,
    )
    decisions: list[InteractionDecision] = []
    worker = threading.Thread(
        target=lambda: decisions.append(broker.request(recovered.pending_interaction)),
        daemon=True,
    )
    worker.start()
    deadline = time.monotonic() + 1.0
    while broker.pending_request is None and time.monotonic() < deadline:
        time.sleep(0.005)

    broker.respond(
        InteractionDecision(
            request_id=request.request_id,
            choice="README.md",
            response="Use the existing README",
        )
    )
    worker.join(timeout=1.0)

    assert decisions[0].request_id == request.request_id
    assert decisions[0].response == "Use the existing README"
    assert store.resume(created.state.session_id).pending_interaction is None
