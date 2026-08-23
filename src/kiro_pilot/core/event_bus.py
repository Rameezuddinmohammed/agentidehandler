"""Async event bus with publish/subscribe pattern."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class EventType(StrEnum):
    """Types of events that can be published on the event bus."""

    APPROVAL_REQUEST = "approval_request"
    DRIFT_DETECTED = "drift_detected"
    ACTION_TAKEN = "action_taken"
    ESCALATION = "escalation"


@dataclass
class BaseEvent:
    """Base class for all events."""

    event_type: EventType = field(init=False)
    timestamp: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ApprovalRequestEvent(BaseEvent):
    """Event fired when an approval is requested."""

    source: str = ""
    action_type: str = ""
    context: dict[str, Any] = field(default_factory=dict)
    risk_level: str = "low"

    def __post_init__(self) -> None:
        self.event_type = EventType.APPROVAL_REQUEST


@dataclass
class DriftDetectedEvent(BaseEvent):
    """Event fired when drift from plan is detected."""

    severity: str = "low"
    description: str = ""
    planned: str = ""
    actual: str = ""

    def __post_init__(self) -> None:
        self.event_type = EventType.DRIFT_DETECTED


@dataclass
class ActionTakenEvent(BaseEvent):
    """Event fired when an action is taken."""

    action: str = ""
    result: str = ""
    automated: bool = True

    def __post_init__(self) -> None:
        self.event_type = EventType.ACTION_TAKEN


@dataclass
class EscalationEvent(BaseEvent):
    """Event fired when an issue is escalated to a human."""

    reason: str = ""
    urgency: str = "normal"
    context: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.event_type = EventType.ESCALATION


# Type alias for event handler callbacks
EventHandler = Callable[[BaseEvent], Coroutine[Any, Any, None]]

# Wildcard subscriber key
WILDCARD = "*"


class EventBus:
    """Async event bus supporting publish/subscribe with wildcard subscriptions and history."""

    def __init__(self, max_history: int = 1000) -> None:
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)
        self._queue: asyncio.Queue[BaseEvent] = asyncio.Queue()
        self._history: list[BaseEvent] = []
        self._max_history = max_history
        self._running = False
        self._task: asyncio.Task[None] | None = None

    @property
    def history(self) -> list[BaseEvent]:
        """Return the event history."""
        return list(self._history)

    def subscribe(self, event_type: str | EventType, handler: EventHandler) -> None:
        """Subscribe a handler to an event type. Use '*' for wildcard (all events)."""
        key = event_type.value if isinstance(event_type, EventType) else event_type
        self._subscribers[key].append(handler)

    def unsubscribe(self, event_type: str | EventType, handler: EventHandler) -> None:
        """Unsubscribe a handler from an event type."""
        key = event_type.value if isinstance(event_type, EventType) else event_type
        if key in self._subscribers:
            self._subscribers[key] = [h for h in self._subscribers[key] if h is not handler]

    async def publish(self, event: BaseEvent) -> None:
        """Publish an event to the bus."""
        await self._queue.put(event)

    async def _process_event(self, event: BaseEvent) -> None:
        """Process a single event by notifying all matching subscribers."""
        # Add to history
        self._history.append(event)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history :]

        # Notify type-specific subscribers
        event_key = event.event_type.value
        handlers = list(self._subscribers.get(event_key, []))

        # Notify wildcard subscribers
        handlers.extend(self._subscribers.get(WILDCARD, []))

        # Execute all handlers
        for handler in handlers:
            try:
                await handler(event)
            except Exception:
                # In production, this would be logged
                pass

    async def start(self) -> None:
        """Start processing events from the queue."""
        self._running = True
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        """Main event processing loop."""
        while self._running:
            try:
                event = await asyncio.wait_for(self._queue.get(), timeout=0.1)
                await self._process_event(event)
            except TimeoutError:
                continue

    async def stop(self) -> None:
        """Stop processing events and drain the queue."""
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

        # Drain remaining events
        while not self._queue.empty():
            event = self._queue.get_nowait()
            await self._process_event(event)

    async def publish_and_process(self, event: BaseEvent) -> None:
        """Publish an event and immediately process it (useful for testing)."""
        await self._process_event(event)
