"""DeepSeek Chat Completions adapter for provider-independent agent types."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator, Sequence
from typing import Any, cast

from coding_agent.cancellation import CancellationToken
from coding_agent.config import AgentConfig
from coding_agent.models.base import (
    ModelProviderError,
    ToolSchema,
    collect_response,
)
from coding_agent.models.capabilities import (
    DEFAULT_COMPACTION_TARGET_RATIO,
    DEFAULT_COMPACTION_TRIGGER_RATIO,
    DEFAULT_EFFECTIVE_CONTEXT_RATIO,
    DEFAULT_MAX_OUTPUT_TOKENS,
    ModelCapabilities,
    deepseek_model_capabilities,
)
from coding_agent.models.streaming import (
    ModelStreamEvent,
    ModelStreamEventKind,
    finish_event,
    reasoning_delta,
    text_delta,
    tool_delta,
    tool_start,
    usage_event,
)
from coding_agent.models.types import Message, MessageRole, ModelResponse, UsageInfo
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
        context_window_tokens: int | None = None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        effective_context_ratio: float = DEFAULT_EFFECTIVE_CONTEXT_RATIO,
        compaction_trigger_ratio: float = DEFAULT_COMPACTION_TRIGGER_RATIO,
        compaction_target_ratio: float = DEFAULT_COMPACTION_TARGET_RATIO,
        thinking_enabled: bool = True,
        sleep: Callable[[float], object] = time.sleep,
        event_sink: EventSink | None = None,
    ) -> None:
        if not model.strip():
            raise ValueError("model must not be empty")
        if type(max_attempts) is not int or max_attempts <= 0:
            raise ValueError("max_attempts must be a positive integer")
        if type(thinking_enabled) is not bool:
            raise TypeError("thinking_enabled must be bool")
        self._client = client
        self._model = model.strip()
        self._capabilities = deepseek_model_capabilities(
            self._model,
            context_window_tokens=context_window_tokens,
            max_output_tokens=max_output_tokens,
            effective_context_ratio=effective_context_ratio,
            compaction_trigger_ratio=compaction_trigger_ratio,
            compaction_target_ratio=compaction_target_ratio,
        )
        self._max_attempts = max_attempts
        self._thinking_enabled = thinking_enabled
        self._sleep = sleep
        self._event_sink = event_sink or NullEventSink()

    @classmethod
    def from_config(
        cls,
        config: AgentConfig,
        *,
        thinking_enabled: bool | None = None,
        event_sink: EventSink | None = None,
    ) -> DeepSeekProvider:
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - packaging failure path
            raise RuntimeError("the OpenAI Python client is not installed") from exc
        return cls(
            client=OpenAI(api_key=config.api_key, base_url=config.base_url),
            model=config.model,
            context_window_tokens=config.context_window_tokens,
            max_output_tokens=config.max_output_tokens,
            effective_context_ratio=config.context_effective_ratio,
            compaction_trigger_ratio=config.compaction_trigger_ratio,
            compaction_target_ratio=config.compaction_target_ratio,
            thinking_enabled=(
                config.thinking_enabled if thinking_enabled is None else thinking_enabled
            ),
            event_sink=event_sink,
        )

    @property
    def capabilities(self) -> ModelCapabilities:
        return self._capabilities

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
    ) -> ModelResponse:
        return collect_response(self, messages, tools)

    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
        cancellation_token: CancellationToken,
    ) -> Iterator[ModelStreamEvent]:
        if not isinstance(cancellation_token, CancellationToken):
            raise TypeError("cancellation_token must be CancellationToken")
        request = {
            "model": self._model,
            "messages": [_to_api_message(message) for message in messages],
            "tools": list(tools),
            "max_tokens": self._capabilities.max_output_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "extra_body": {
                "thinking": {"type": "enabled" if self._thinking_enabled else "disabled"}
            },
        }
        for attempt in range(1, self._max_attempts + 1):
            raw_stream: object | None = None
            progress_started = False
            pending_events: list[ModelStreamEvent] = []
            tool_calls: dict[int, tuple[str, str]] = {}
            try:
                if cancellation_token.cancelled:
                    raise ModelProviderError("cancelled", retryable=False)
                client = cast(Any, self._client)
                completions = client.chat.completions
                raw_stream = completions.create(**request)
                for chunk in raw_stream:
                    if cancellation_token.cancelled:
                        raise ModelProviderError("cancelled", retryable=False)
                    for event in _parse_stream_chunk(chunk, tool_calls):
                        is_progress = event.kind in {
                            ModelStreamEventKind.TEXT_DELTA,
                            ModelStreamEventKind.REASONING_DELTA,
                            ModelStreamEventKind.TOOL_CALL_DELTA,
                        }
                        if not progress_started and not is_progress:
                            pending_events.append(event)
                            continue
                        if not progress_started:
                            progress_started = True
                            yield from pending_events
                            pending_events.clear()
                        yield event
                yield from pending_events
                return
            except Exception as exc:
                _close_stream(raw_stream)
                error = exc if isinstance(exc, ModelProviderError) else _map_client_error(exc)
                if progress_started or not error.retryable or attempt == self._max_attempts:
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
        raise ModelProviderError("internal_error", retryable=False)  # pragma: no cover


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
    if message.role is MessageRole.ASSISTANT and message.reasoning_content is not None:
        api_message["reasoning_content"] = message.reasoning_content
    if message.role is MessageRole.TOOL:
        api_message["tool_call_id"] = message.tool_call_id
    return api_message


def _parse_stream_chunk(
    raw: object,
    tool_calls: dict[int, tuple[str, str]],
) -> list[ModelStreamEvent]:
    try:
        chunk = cast(Any, raw)
        choices = chunk.choices
        usage = chunk.usage
        if not isinstance(choices, list) or len(choices) > 1:
            raise TypeError("choices must be a list containing at most one item")
        events: list[ModelStreamEvent] = []
        if choices:
            choice = choices[0]
            delta = choice.delta
            content = getattr(delta, "content", None)
            reasoning = getattr(delta, "reasoning_content", None)
            raw_tool_calls = getattr(delta, "tool_calls", None) or []
            if content is not None and not isinstance(content, str):
                raise TypeError("content delta must be a string")
            if reasoning is not None and not isinstance(reasoning, str):
                raise TypeError("reasoning delta must be a string")
            if content:
                events.append(text_delta(content))
            if reasoning:
                events.append(reasoning_delta(reasoning))
            if not isinstance(raw_tool_calls, list):
                raise TypeError("tool_calls must be a list")
            for raw_call in raw_tool_calls:
                events.extend(_parse_stream_tool_call(raw_call, tool_calls))
            finish_reason = choice.finish_reason
            if finish_reason is not None:
                if not isinstance(finish_reason, str):
                    raise TypeError("finish_reason must be a string")
                events.append(finish_event(finish_reason))
        if usage is not None:
            events.append(
                usage_event(
                    UsageInfo(
                        prompt_tokens=usage.prompt_tokens,
                        completion_tokens=usage.completion_tokens,
                        total_tokens=usage.total_tokens,
                    )
                )
            )
        if not choices and usage is None:
            raise TypeError("stream chunk must contain a choice or usage")
        return events
    except ModelProviderError:
        raise
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModelProviderError("invalid_response", retryable=False) from exc


def _parse_stream_tool_call(
    raw: object,
    tool_calls: dict[int, tuple[str, str]],
) -> list[ModelStreamEvent]:
    try:
        raw_call = cast(Any, raw)
        index = raw_call.index
        if type(index) is not int or index < 0:
            raise TypeError("tool call index must be a non-negative integer")
        existing = tool_calls.get(index)
        raw_type = getattr(raw_call, "type", "function")
        if raw_type != "function" and not (existing is not None and raw_type is None):
            raise TypeError("unsupported tool call type")
        function = raw_call.function
        call_id = getattr(raw_call, "id", None)
        name = getattr(function, "name", None)
        arguments = getattr(function, "arguments", None)
        events: list[ModelStreamEvent] = []
        if existing is None:
            if not isinstance(call_id, str) or not call_id.strip():
                raise TypeError("first tool call chunk must include id")
            if not isinstance(name, str) or not name.strip():
                raise TypeError("first tool call chunk must include name")
            tool_calls[index] = (call_id, name)
            events.append(tool_start(index=index, call_id=call_id, name=name))
        else:
            if call_id is not None and call_id != existing[0]:
                raise TypeError("tool call id changed during stream")
            if name is not None and name != existing[1]:
                raise TypeError("tool call name changed during stream")
        if arguments is not None:
            if not isinstance(arguments, str):
                raise TypeError("tool call arguments delta must be a string")
            if arguments:
                events.append(tool_delta(index=index, arguments_delta=arguments))
        return events
    except ModelProviderError:
        raise
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModelProviderError("invalid_response", retryable=False) from exc


def _close_stream(raw_stream: object | None) -> None:
    if raw_stream is None:
        return
    close = getattr(raw_stream, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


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
