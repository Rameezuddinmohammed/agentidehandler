"""Tests for the async event bus."""

from __future__ import annotations

import pytest

from kiro_pilot.core.event_bus import (
    WILDCARD,
    ActionTakenEvent,
    ApprovalRequestEvent,
    BaseEvent,
    DriftDetectedEvent,
    EscalationEvent,
    EventBus,
    EventType,
)


@pytest.mark.asyncio
async def test_subscribe_and_publish(event_bus: EventBus) -> None:
    """Test that subscribers receive published events."""
    received: list[BaseEvent] = []

    async def handler(event: BaseEvent) -> None:
        received.append(event)

    event_bus.subscribe(EventType.APPROVAL_REQUEST, handler)

    event = ApprovalRequestEvent(
        source="test",
        action_type="file_create",
        context={"file": "test.py"},
        risk_level="low",
    )
    await event_bus.publish_and_process(event)

    assert len(received) == 1
    assert received[0].event_type == EventType.APPROVAL_REQUEST
    assert isinstance(received[0], ApprovalRequestEvent)
    assert received[0].source == "test"


@pytest.mark.asyncio
async def test_multiple_subscribers(event_bus: EventBus) -> None:
    """Test that multiple subscribers all receive events."""
    received_a: list[BaseEvent] = []
    received_b: list[BaseEvent] = []

    async def handler_a(event: BaseEvent) -> None:
        received_a.append(event)

    async def handler_b(event: BaseEvent) -> None:
        received_b.append(event)

    event_bus.subscribe(EventType.DRIFT_DETECTED, handler_a)
    event_bus.subscribe(EventType.DRIFT_DETECTED, handler_b)

    event = DriftDetectedEvent(
        severity="high",
        description="Drift from plan",
        planned="feature A",
        actual="feature B",
    )
    await event_bus.publish_and_process(event)

    assert len(received_a) == 1
    assert len(received_b) == 1


@pytest.mark.asyncio
async def test_wildcard_subscriber(event_bus: EventBus) -> None:
    """Test that wildcard subscribers receive all events."""
    received: list[BaseEvent] = []

    async def handler(event: BaseEvent) -> None:
        received.append(event)

    event_bus.subscribe(WILDCARD, handler)

    # Publish different event types
    await event_bus.publish_and_process(
        ApprovalRequestEvent(source="test", action_type="create")
    )
    await event_bus.publish_and_process(
        DriftDetectedEvent(severity="low", description="minor drift")
    )
    await event_bus.publish_and_process(
        ActionTakenEvent(action="approve", result="success")
    )

    assert len(received) == 3
    assert received[0].event_type == EventType.APPROVAL_REQUEST
    assert received[1].event_type == EventType.DRIFT_DETECTED
    assert received[2].event_type == EventType.ACTION_TAKEN


@pytest.mark.asyncio
async def test_event_history(event_bus: EventBus) -> None:
    """Test that event history is maintained."""
    event1 = ApprovalRequestEvent(source="test1", action_type="create")
    event2 = DriftDetectedEvent(severity="medium", description="drift")
    event3 = EscalationEvent(reason="high risk", urgency="high")

    await event_bus.publish_and_process(event1)
    await event_bus.publish_and_process(event2)
    await event_bus.publish_and_process(event3)

    history = event_bus.history
    assert len(history) == 3
    assert history[0].event_type == EventType.APPROVAL_REQUEST
    assert history[1].event_type == EventType.DRIFT_DETECTED
    assert history[2].event_type == EventType.ESCALATION


@pytest.mark.asyncio
async def test_history_max_size() -> None:
    """Test that history is bounded by max_history."""
    bus = EventBus(max_history=5)

    for i in range(10):
        await bus.publish_and_process(
            ActionTakenEvent(action=f"action_{i}", result="ok")
        )

    assert len(bus.history) == 5
    # Should have the last 5 events
    assert bus.history[0].action == "action_5"  # type: ignore[attr-defined]
    assert bus.history[4].action == "action_9"  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_unsubscribe(event_bus: EventBus) -> None:
    """Test that unsubscribing stops delivery."""
    received: list[BaseEvent] = []

    async def handler(event: BaseEvent) -> None:
        received.append(event)

    event_bus.subscribe(EventType.ACTION_TAKEN, handler)

    # First event should be received
    await event_bus.publish_and_process(
        ActionTakenEvent(action="first", result="ok")
    )
    assert len(received) == 1

    # Unsubscribe
    event_bus.unsubscribe(EventType.ACTION_TAKEN, handler)

    # Second event should not be received
    await event_bus.publish_and_process(
        ActionTakenEvent(action="second", result="ok")
    )
    assert len(received) == 1


@pytest.mark.asyncio
async def test_subscriber_isolation(event_bus: EventBus) -> None:
    """Test that subscribers only receive their event types."""
    approval_events: list[BaseEvent] = []
    drift_events: list[BaseEvent] = []

    async def approval_handler(event: BaseEvent) -> None:
        approval_events.append(event)

    async def drift_handler(event: BaseEvent) -> None:
        drift_events.append(event)

    event_bus.subscribe(EventType.APPROVAL_REQUEST, approval_handler)
    event_bus.subscribe(EventType.DRIFT_DETECTED, drift_handler)

    await event_bus.publish_and_process(
        ApprovalRequestEvent(source="test", action_type="create")
    )
    await event_bus.publish_and_process(
        DriftDetectedEvent(severity="high", description="big drift")
    )

    assert len(approval_events) == 1
    assert len(drift_events) == 1


@pytest.mark.asyncio
async def test_event_types() -> None:
    """Test that all event types are properly initialized."""
    approval = ApprovalRequestEvent(source="s", action_type="a")
    assert approval.event_type == EventType.APPROVAL_REQUEST

    drift = DriftDetectedEvent(severity="low", description="d")
    assert drift.event_type == EventType.DRIFT_DETECTED

    action = ActionTakenEvent(action="a", result="r")
    assert action.event_type == EventType.ACTION_TAKEN

    escalation = EscalationEvent(reason="r", urgency="high")
    assert escalation.event_type == EventType.ESCALATION


@pytest.mark.asyncio
async def test_handler_exception_does_not_stop_processing(event_bus: EventBus) -> None:
    """Test that a failing handler does not prevent other handlers from running."""
    received: list[BaseEvent] = []

    async def failing_handler(event: BaseEvent) -> None:
        raise ValueError("Handler failed")

    async def working_handler(event: BaseEvent) -> None:
        received.append(event)

    event_bus.subscribe(EventType.ACTION_TAKEN, failing_handler)
    event_bus.subscribe(EventType.ACTION_TAKEN, working_handler)

    await event_bus.publish_and_process(
        ActionTakenEvent(action="test", result="ok")
    )

    # Working handler should still receive the event
    assert len(received) == 1
