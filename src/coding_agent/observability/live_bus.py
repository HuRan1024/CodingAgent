"""Thread-safe best-effort delivery of live Agent events."""

from __future__ import annotations

import threading
from collections.abc import Callable

from coding_agent.observability.events import AgentEvent

EventSubscriber = Callable[[AgentEvent], object]


class LiveEventBus:
    """Publish ordered event copies without letting consumers affect the worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[EventSubscriber] = []

    def subscribe(self, subscriber: EventSubscriber) -> Callable[[], None]:
        if not callable(subscriber):
            raise TypeError("subscriber must be callable")
        with self._lock:
            self._subscribers.append(subscriber)

        def unsubscribe() -> None:
            with self._lock:
                try:
                    self._subscribers.remove(subscriber)
                except ValueError:
                    pass

        return unsubscribe

    def publish(self, event: AgentEvent) -> None:
        if not isinstance(event, AgentEvent):
            raise TypeError("event must be AgentEvent")
        with self._lock:
            subscribers = tuple(self._subscribers)
        for subscriber in subscribers:
            delivered = AgentEvent(
                kind=event.kind,
                timestamp=event.timestamp,
                session_id=event.session_id,
                data=event.data,
            )
            try:
                subscriber(delivered)
            except Exception:
                continue

    def emit(self, event: AgentEvent) -> None:
        self.publish(event)
