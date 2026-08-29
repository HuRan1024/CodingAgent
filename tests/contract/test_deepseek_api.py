"""Opt-in tests for the live DeepSeek Chat Completions contract."""

from __future__ import annotations

import os

import pytest

from coding_agent.cancellation import CancellationToken
from coding_agent.config import AgentConfig
from coding_agent.models.deepseek import DeepSeekProvider
from coding_agent.models.streaming import ModelStreamAssembler, ModelStreamEventKind
from coding_agent.models.types import Message, MessageRole
from coding_agent.tools.control import FinishTaskTool, UpdatePlanTool

pytestmark = pytest.mark.contract


def _live_provider(*, thinking_enabled: bool = False) -> DeepSeekProvider:
    if not os.environ.get("DEEPSEEK_API_KEY", "").strip():
        pytest.skip("DEEPSEEK_API_KEY is not set")
    return DeepSeekProvider.from_config(
        AgentConfig.from_env(),
        thinking_enabled=thinking_enabled,
    )


def test_deepseek_streams_text_finish_and_usage_events() -> None:
    events = list(
        _live_provider().stream(
            [Message(role=MessageRole.USER, content="Reply with exactly: streamed-pong")],
            [],
            CancellationToken(),
        )
    )

    assert any(event.kind is ModelStreamEventKind.TEXT_DELTA for event in events)
    assert sum(event.kind is ModelStreamEventKind.FINISH for event in events) == 1
    assert sum(event.kind is ModelStreamEventKind.USAGE for event in events) == 1
    assembler = ModelStreamAssembler()
    for event in events:
        assembler.accept(event)
    response = assembler.finish()
    assert response.message.content is not None
    assert response.message.content.strip() == "streamed-pong"
    assert response.usage.total_tokens > 0


def test_deepseek_thinking_stream_returns_replayable_reasoning() -> None:
    provider = _live_provider(thinking_enabled=True)
    response = provider.complete(
        [
            Message(
                role=MessageRole.USER,
                content="Think briefly, then reply with exactly: reasoning-pong",
            )
        ],
        [],
    )

    assert response.message.reasoning_content
    follow_up = provider.complete(
        [
            Message(role=MessageRole.USER, content="Start a two-turn check."),
            response.message,
            Message(role=MessageRole.USER, content="Reply with exactly: replay-pong"),
        ],
        [],
    )
    assert follow_up.message.content is not None
    assert follow_up.message.content.strip() == "replay-pong"


def test_deepseek_streams_and_assembles_a_tool_call() -> None:
    tools = [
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
    ]
    assembler = ModelStreamAssembler()
    for event in _live_provider().stream(
        [
            Message(
                role=MessageRole.USER,
                content=(
                    "Use echo once with value 'stream-contract'. "
                    "Do not answer without calling the function."
                ),
            )
        ],
        tools,
        CancellationToken(),
    ):
        assembler.accept(event)

    response = assembler.finish()
    assert len(response.message.tool_calls) == 1
    assert response.message.tool_calls[0].name == "echo"
    assert response.message.tool_calls[0].arguments == {"value": "stream-contract"}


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


def test_deepseek_consumes_a_tool_result_in_the_next_round() -> None:
    provider = _live_provider()
    tools = [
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
    ]
    user_message = Message(
        role=MessageRole.USER,
        content=(
            "Call the echo function exactly once with value 'contract-round-trip'. "
            "After receiving its result, reply with exactly: round-trip-complete"
        ),
    )

    first_response = provider.complete([user_message], tools)

    assert len(first_response.message.tool_calls) == 1
    tool_call = first_response.message.tool_calls[0]
    assert tool_call.name == "echo"
    assert tool_call.arguments == {"value": "contract-round-trip"}

    second_response = provider.complete(
        [
            user_message,
            first_response.message,
            Message(
                role=MessageRole.TOOL,
                content='{"value":"contract-round-trip"}',
                tool_call_id=tool_call.id,
            ),
        ],
        tools,
    )

    assert second_response.message.tool_calls == []
    assert second_response.message.content is not None
    assert second_response.message.content.strip() == "round-trip-complete"
    assert second_response.usage.total_tokens > 0


def test_deepseek_returns_nested_update_plan_arguments() -> None:
    response = _live_provider().complete(
        [
            Message(
                role=MessageRole.USER,
                content=(
                    "Call update_plan exactly once with one item. Use id 'contract-step', "
                    "description 'Validate the live contract', status 'in_progress', and "
                    "verification 'Run the contract test'. Do not answer without calling "
                    "the function."
                ),
            )
        ],
        [UpdatePlanTool.spec.to_api_schema()],
    )

    assert len(response.message.tool_calls) == 1
    tool_call = response.message.tool_calls[0]
    assert tool_call.name == "update_plan"
    assert tool_call.arguments == {
        "items": [
            {
                "id": "contract-step",
                "description": "Validate the live contract",
                "status": "in_progress",
                "verification": "Run the contract test",
            }
        ]
    }


def test_deepseek_returns_complete_finish_task_arguments() -> None:
    response = _live_provider().complete(
        [
            Message(
                role=MessageRole.USER,
                content=(
                    "Call finish_task exactly once with summary 'Contract verified', "
                    "verification 'Live API contract test passed', and limitations "
                    "'No end-to-end CLI coverage'. Do not answer without calling the function."
                ),
            )
        ],
        [FinishTaskTool.spec.to_api_schema()],
    )

    assert len(response.message.tool_calls) == 1
    tool_call = response.message.tool_calls[0]
    assert tool_call.name == "finish_task"
    assert tool_call.arguments == {
        "summary": "Contract verified",
        "verification": "Live API contract test passed",
        "limitations": "No end-to-end CLI coverage",
    }
