"""DeepSeek Chat Completions adapter for provider-independent agent types."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from typing import Any, cast

from coding_agent.config import AgentConfig
from coding_agent.models.base import ModelProviderError, ToolSchema
from coding_agent.models.types import (
    Message,
    MessageRole,
    ModelResponse,
    ToolCall,
    UsageInfo,
)
from coding_agent.observability.events import (
    AgentEvent,
    EventKind,
    EventSink,
    NullEventSink,
    emit_safely,
)

_RECOVERABLE_CONNECTION_ERROR_NAMES = {
    "APIConnectionError",
    "APITimeoutError",
}


class DeepSeekProvider:
    def __init__(
        self,
        client: object,
        model: str,
        *,
        max_attempts: int = 3,
        sleep: Callable[[float], object] = time.sleep,
        event_sink: EventSink | None = None,
    ) -> None:
        if not model.strip():
            raise ValueError("model must not be empty")
        if type(max_attempts) is not int or max_attempts <= 0:
            raise ValueError("max_attempts must be a positive integer")
        self._client = client
        self._model = model.strip()
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._event_sink = event_sink or NullEventSink()

    @classmethod
    def from_config(
        cls,
        config: AgentConfig,
        *,
        event_sink: EventSink | None = None,
    ) -> DeepSeekProvider:
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - packaging failure path
            raise RuntimeError("the OpenAI Python client is not installed") from exc
        return cls(
            client=OpenAI(api_key=config.api_key, base_url=config.base_url),
            model=config.model,
            event_sink=event_sink,
        )

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
    ) -> ModelResponse:
        request = {
            "model": self._model,
            "messages": [_to_api_message(message) for message in messages],
            "tools": list(tools),
            "stream": False,
            "extra_body": {"thinking": {"type": "disabled"}},
        }
        raw_response: object | None = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                client = cast(Any, self._client)
                completions = client.chat.completions
                raw_response = completions.create(**request)
                break
            except Exception as exc:
                error = _map_client_error(exc)
                if not error.retryable or attempt == self._max_attempts:
                    raise error from exc
                delay_seconds = 0.5 * (2 ** (attempt - 1))
                emit_safely(
                    self._event_sink,
                    AgentEvent.now(
                        EventKind.MODEL_RETRY,
                        session_id=None,
                        data={
                            "attempt": attempt,
                            "next_attempt": attempt + 1,
                            "delay_seconds": delay_seconds,
                            "error_type": error.error_type,
                            "retryable": error.retryable,
                            "request_id": error.request_id,
                            "status_code": error.status_code,
                        },
                    ),
                )
                self._sleep(delay_seconds)
        if raw_response is None:  # pragma: no cover - guarded by the loop above
            raise ModelProviderError("internal_error", retryable=False)
        return _parse_chat_completion(raw_response)


def _to_api_message(message: Message) -> dict[str, Any]:
    api_message: dict[str, Any] = {
        "role": message.role.value,
        "content": message.content,
    }
    if message.role is MessageRole.ASSISTANT and message.tool_calls:
        api_message["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(
                        call.arguments,
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                },
            }
            for call in message.tool_calls
        ]
    if message.role is MessageRole.TOOL:
        api_message["tool_call_id"] = message.tool_call_id
    return api_message


def _parse_chat_completion(raw: object) -> ModelResponse:
    try:
        raw_completion = cast(Any, raw)
        choices = raw_completion.choices
        if not isinstance(choices, list) or not choices:
            raise TypeError("choices must be a non-empty list")
        choice = choices[0]
        raw_message = choice.message
        raw_tool_calls = getattr(raw_message, "tool_calls", None) or []
        if not isinstance(raw_tool_calls, list):
            raise TypeError("tool_calls must be a list")
        tool_calls = [_parse_tool_call(call) for call in raw_tool_calls]
        usage = raw_completion.usage
        return ModelResponse(
            message=Message(
                role=MessageRole.ASSISTANT,
                content=raw_message.content,
                tool_calls=tool_calls,
            ),
            finish_reason=choice.finish_reason,
            usage=UsageInfo(
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                total_tokens=usage.total_tokens,
            ),
        )
    except ModelProviderError:
        raise
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModelProviderError("invalid_response", retryable=False) from exc


def _parse_tool_call(raw: object) -> ToolCall:
    try:
        raw_call = cast(Any, raw)
        if getattr(raw_call, "type", "function") != "function":
            raise TypeError("unsupported tool call type")
        function = raw_call.function
        arguments = json.loads(function.arguments)
        if not isinstance(arguments, dict):
            raise TypeError("tool arguments must be a JSON object")
        return ToolCall(
            id=raw_call.id,
            name=function.name,
            arguments=arguments,
        )
    except (AttributeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ModelProviderError("invalid_response", retryable=False) from exc


def _map_client_error(exc: Exception) -> ModelProviderError:
    status_code_value = getattr(exc, "status_code", None)
    status_code = status_code_value if type(status_code_value) is int else None
    request_id_value = getattr(exc, "request_id", None)
    request_id = request_id_value if isinstance(request_id_value, str) else None
    if status_code in (401, 403):
        error_type = "authentication_error"
        retryable = False
    elif status_code == 429:
        error_type = "rate_limit_error"
        retryable = True
    elif status_code is not None and status_code >= 500:
        error_type = "server_error"
        retryable = True
    elif isinstance(exc, (ConnectionError, TimeoutError)) or type(exc).__name__ in (
        _RECOVERABLE_CONNECTION_ERROR_NAMES
    ):
        error_type = "connection_error"
        retryable = True
    else:
        error_type = "api_error"
        retryable = False
    return ModelProviderError(
        error_type,
        retryable=retryable,
        request_id=request_id,
        status_code=status_code,
    )
