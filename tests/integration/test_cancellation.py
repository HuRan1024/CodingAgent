from __future__ import annotations

import threading
import time
from pathlib import Path

from coding_agent.agent.controller import AgentController
from coding_agent.agent.termination import TerminationReason
from coding_agent.application.runner import ApplicationRunner
from coding_agent.cancellation import CancellationToken
from coding_agent.interaction.broker import InteractionBroker
from coding_agent.models.streaming import text_delta
from coding_agent.models.types import MessageRole
from coding_agent.persistence.store import SessionStore
from coding_agent.tools.base import ToolContext
from coding_agent.tools.registry import ToolRegistry, ToolRuntime


class BlockingStreamingProvider:
    def __init__(self) -> None:
        self.started = threading.Event()

    def stream(self, messages, tools, cancellation_token: CancellationToken):
        self.started.set()
        yield text_delta("partial draft")
        while not cancellation_token.cancelled:
            time.sleep(0.005)


def test_runner_cancels_model_stream_without_committing_partial_assistant(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = SessionStore(workspace, state_root=tmp_path / "state")
    recovery = store.create()
    provider = BlockingStreamingProvider()
    broker = InteractionBroker(
        store.journal(recovery.state.session_id),
        session_id=recovery.state.session_id,
    )
    controller = AgentController(
        provider=provider,
        runtime=ToolRuntime(ToolRegistry(), ToolContext.new(workspace)),
        state=recovery.state,
    )
    runner = ApplicationRunner(
        controller=controller,
        state=recovery.state,
        session_store=store,
        interaction_broker=broker,
    )

    runner.start("cancel the stream")
    assert provider.started.wait(timeout=1.0)
    runner.cancel()
    report = runner.wait(timeout=1.0)

    assert report.stop_reason is TerminationReason.USER_CANCELLED
    assert [message.role for message in recovery.state.messages] == [MessageRole.USER]
    restored = store.resume(recovery.state.session_id)
    assert [message.role for message in restored.state.messages] == [MessageRole.USER]
