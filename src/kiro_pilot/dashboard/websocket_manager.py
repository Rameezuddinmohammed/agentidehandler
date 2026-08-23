"""WebSocket connection manager for real-time event broadcasting."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict
from typing import Any

from fastapi import WebSocket

from kiro_pilot.core.event_bus import BaseEvent, EventBus

logger = logging.getLogger(__name__)


class WebSocketManager:
    """Manages active WebSocket connections and broadcasts events.

    Subscribes to all event bus events (wildcard) and broadcasts them
    as JSON to all connected dashboard clients. Handles client
    connect/disconnect gracefully.
    """

    def __init__(self, event_bus: EventBus) -> None:
        """Initialize the WebSocket manager.

        Args:
            event_bus: The event bus to subscribe to for broadcasting.
        """
        self._event_bus = event_bus
        self._connections: list[WebSocket] = []
        self._lock = asyncio.Lock()

    @property
    def active_connections(self) -> list[WebSocket]:
        """Get the list of active WebSocket connections."""
        return list(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        """Accept a new WebSocket connection.

        Args:
            websocket: The WebSocket connection to accept.
        """
        await websocket.accept()
        async with self._lock:
            self._connections.append(websocket)
        logger.info("WebSocket client connected. Total: %d", len(self._connections))

    async def disconnect(self, websocket: WebSocket) -> None:
        """Remove a disconnected WebSocket.

        Args:
            websocket: The WebSocket connection to remove.
        """
        async with self._lock:
            if websocket in self._connections:
                self._connections.remove(websocket)
        logger.info("WebSocket client disconnected. Total: %d", len(self._connections))

    async def broadcast(self, message: dict[str, Any]) -> None:
        """Broadcast a JSON message to all connected clients.

        Args:
            message: Dictionary to serialize and send as JSON.
        """
        if not self._connections:
            return

        data = json.dumps(message, default=str)
        disconnected: list[WebSocket] = []

        async with self._lock:
            for connection in self._connections:
                try:
                    await connection.send_text(data)
                except Exception:
                    disconnected.append(connection)

            for conn in disconnected:
                if conn in self._connections:
                    self._connections.remove(conn)

    async def handle_event(self, event: BaseEvent) -> None:
        """Handle an event from the event bus by broadcasting to all clients.

        Args:
            event: The event to broadcast.
        """
        message = {
            "type": event.event_type.value,
            "timestamp": event.timestamp,
            "metadata": event.metadata,
            "data": _event_to_dict(event),
        }
        await self.broadcast(message)

    def subscribe_to_events(self) -> None:
        """Subscribe to all event bus events using wildcard."""
        self._event_bus.subscribe("*", self.handle_event)

    def unsubscribe_from_events(self) -> None:
        """Unsubscribe from all event bus events."""
        self._event_bus.unsubscribe("*", self.handle_event)


def _event_to_dict(event: BaseEvent) -> dict[str, Any]:
    """Convert an event dataclass to a dictionary for serialization.

    Args:
        event: The event to convert.

    Returns:
        Dictionary representation of the event.
    """
    try:
        data = asdict(event)
        # Remove fields already in the wrapper
        data.pop("event_type", None)
        data.pop("timestamp", None)
        data.pop("metadata", None)
        return data
    except Exception:
        return {}
