"""Opt-in tests for the live DeepSeek Chat Completions contract."""

from __future__ import annotations

import os

import pytest

from coding_agent.config import AgentConfig
from coding_agent.models.deepseek import DeepSeekProvider
from coding_agent.models.types import Message, MessageRole

pytestmark = pytest.mark.contract


def _live_provider() -> DeepSeekProvider:
    if not os.environ.get("DEEPSEEK_API_KEY", "").strip():
        pytest.skip("DEEPSEEK_API_KEY is not set")
    return DeepSeekProvider.from_config(AgentConfig.from_env())


def test_deepseek_returns_a_plain_assistant_message() -> None:
    response = _live_provider().complete(
        [Message(role=MessageRole.USER, content="Reply with exactly: pong")],
        [],
    )

    assert response.message.role is MessageRole.ASSISTANT
    assert response.message.content
    assert response.finish_reason is not None
    assert response.usage.total_tokens > 0


def test_deepseek_returns_a_parseable_tool_call() -> None:
    response = _live_provider().complete(
        [
            Message(
                role=MessageRole.USER,
                content=(
                    "Use the echo function once with the value 'contract-test'. "
                    "Do not answer without calling the function."
                ),
            )
        ],
        [
            {
                "type": "function",
                "function": {
                    "name": "echo",
                    "description": "Echo a supplied value",
                    "parameters": {
                        "type": "object",
                        "properties": {"value": {"type": "string"}},
                        "required": ["value"],
                        "additionalProperties": False,
                    },
                },
            }
        ],
    )

    assert len(response.message.tool_calls) == 1
    assert response.message.tool_calls[0].name == "echo"
    assert response.message.tool_calls[0].arguments == {"value": "contract-test"}
