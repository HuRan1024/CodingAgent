from __future__ import annotations

from coding_agent.observability.events import AgentEvent, EventKind
from coding_agent.observability.live_bus import LiveEventBus


def _event(kind: EventKind, value: str) -> AgentEvent:
    return AgentEvent.now(kind, session_id=None, data={"value": value})


def test_live_bus_preserves_order_and_isolates_failing_subscriber() -> None:
    bus = LiveEventBus()
    received: list[tuple[EventKind, str]] = []

    def failing_consumer(event: AgentEvent) -> None:
        event.data["value"] = "corrupted"
        raise RuntimeError("UI failed")

    bus.subscribe(failing_consumer)
    bus.subscribe(lambda event: received.append((event.kind, str(event.data["value"]))))

    events = [
        _event(EventKind.MODEL_STREAM_EVENT, "text-1"),
        _event(EventKind.MODEL_STREAM_EVENT, "reasoning-1"),
        _event(EventKind.TOOL_CALL_STARTED, "tool"),
        _event(EventKind.MODEL_CALL_FAILED, "error"),
        _event(EventKind.TASK_TERMINATED, "finish"),
    ]
    for event in events:
        bus.publish(event)

    assert received == [(event.kind, str(event.data["value"])) for event in events]


def test_live_bus_unsubscribe_stops_future_delivery() -> None:
    bus = LiveEventBus()
    received: list[str] = []
    unsubscribe = bus.subscribe(lambda event: received.append(str(event.data["value"])))

    bus.emit(_event(EventKind.STATE_TRANSITION, "first"))
    unsubscribe()
    unsubscribe()
    bus.emit(_event(EventKind.STATE_TRANSITION, "second"))

    assert received == ["first"]
