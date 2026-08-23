"""Notification manager implementing IDashboard with smart notification levels."""

from __future__ import annotations

import logging
import time
import uuid
from enum import StrEnum
from typing import Any

from kiro_pilot.core.interfaces import IDashboard

logger = logging.getLogger(__name__)


class NotificationLevel(StrEnum):
    """Notification severity levels."""

    SILENT = "silent"
    TOAST = "toast"
    DASHBOARD = "dashboard"
    URGENT = "urgent"


class NotificationManager(IDashboard):
    """Manages notifications with smart escalation based on event patterns.

    Implements IDashboard to provide notify, get_status, and escalate_to_human.
    Uses cooldown periods to avoid notification spam and escalates notification
    levels based on event frequency and severity.
    """

    def __init__(
        self,
        cooldown_seconds: float = 30.0,
        drift_threshold: float = 50.0,
        escalation_repeat_window: float = 120.0,
    ) -> None:
        """Initialize the notification manager.

        Args:
            cooldown_seconds: Minimum seconds between notifications of same level.
            drift_threshold: Drift score above which triggers TOAST notification.
            escalation_repeat_window: Window in seconds for detecting repeated escalations.
        """
        self._cooldown_seconds = cooldown_seconds
        self._drift_threshold = drift_threshold
        self._escalation_repeat_window = escalation_repeat_window
        self._last_notification_time: dict[str, float] = {}
        self._notifications: list[dict[str, Any]] = []
        self._escalations: dict[str, dict[str, Any]] = {}
        self._escalation_timestamps: list[float] = []
        self._drift_scores: list[tuple[float, float]] = []  # (timestamp, score)
        self._running = True
        self._start_time = time.time()

    @property
    def notifications(self) -> list[dict[str, Any]]:
        """Get the notification history."""
        return list(self._notifications)

    @property
    def pending_escalations(self) -> dict[str, dict[str, Any]]:
        """Get pending escalations."""
        return {
            k: v for k, v in self._escalations.items() if v.get("status") == "pending"
        }

    def determine_level(
        self, message: str, level: str = "info", context: dict[str, Any] | None = None
    ) -> NotificationLevel:
        """Determine the appropriate notification level.

        Logic:
        - Routine auto-approvals -> SILENT (just log)
        - First drift detection above threshold -> TOAST
        - Escalation needed -> DASHBOARD (open browser)
        - Repeated escalations or high drift score -> URGENT (toast + dashboard)

        Args:
            message: The notification message.
            level: The base level hint (info, warning, error).
            context: Additional context for decision-making.

        Returns:
            The determined NotificationLevel.
        """
        context = context or {}
        event_type = context.get("event_type", "")
        drift_score = context.get("drift_score", 0.0)

        # Check for repeated escalations
        now = time.time()
        recent_escalations = [
            t
            for t in self._escalation_timestamps
            if now - t < self._escalation_repeat_window
        ]

        # High drift score -> URGENT
        if drift_score > 80:
            return NotificationLevel.URGENT

        # Repeated escalations -> URGENT
        if len(recent_escalations) >= 3:
            return NotificationLevel.URGENT

        # Escalation event -> DASHBOARD
        if event_type == "escalation" or level == "escalation":
            return NotificationLevel.DASHBOARD

        # Drift above threshold -> TOAST
        if event_type == "drift_detected" and drift_score > self._drift_threshold:
            return NotificationLevel.TOAST

        # Warning level -> TOAST
        if level == "warning":
            return NotificationLevel.TOAST

        # Everything else (routine approvals, info) -> SILENT
        return NotificationLevel.SILENT

    def _is_in_cooldown(self, level: str) -> bool:
        """Check if a notification level is in cooldown period.

        Args:
            level: The notification level to check.

        Returns:
            True if in cooldown, False otherwise.
        """
        last_time = self._last_notification_time.get(level)
        if last_time is None:
            return False
        return (time.time() - last_time) < self._cooldown_seconds

    async def notify(self, message: str, level: str = "info") -> None:
        """Send a notification to the dashboard.

        Args:
            message: The notification message.
            level: Severity level (info, warning, error, escalation).
        """
        context: dict[str, Any] = {}

        # Extract event type from message for level determination
        if "drift" in message.lower():
            context["event_type"] = "drift_detected"
        elif "escalat" in message.lower():
            context["event_type"] = "escalation"
        elif "approv" in message.lower():
            context["event_type"] = "approval"

        notification_level = self.determine_level(message, level, context)

        # Check cooldown (SILENT notifications are always allowed)
        if notification_level != NotificationLevel.SILENT:
            if self._is_in_cooldown(notification_level.value):
                logger.debug(
                    "Notification suppressed by cooldown: %s (%s)",
                    message,
                    notification_level.value,
                )
                return

        notification = {
            "id": str(uuid.uuid4()),
            "message": message,
            "level": level,
            "notification_level": notification_level.value,
            "timestamp": time.time(),
        }
        self._notifications.append(notification)
        self._last_notification_time[notification_level.value] = time.time()

        logger.info("Notification [%s]: %s", notification_level.value, message)

    async def get_status(self) -> dict[str, Any]:
        """Get the current system status.

        Returns:
            Dictionary with running state, uptime, and notification stats.
        """
        return {
            "running": self._running,
            "uptime_seconds": time.time() - self._start_time,
            "total_notifications": len(self._notifications),
            "pending_escalations": len(self.pending_escalations),
            "notification_levels": {
                level.value: sum(
                    1
                    for n in self._notifications
                    if n["notification_level"] == level.value
                )
                for level in NotificationLevel
            },
        }

    async def escalate_to_human(self, reason: str, context: dict[str, Any]) -> None:
        """Escalate an issue to a human operator.

        Creates a pending escalation and records the escalation timestamp
        for repeated-escalation detection.

        Args:
            reason: Why this issue is being escalated.
            context: Additional context about the escalation.
        """
        escalation_id = str(uuid.uuid4())
        self._escalations[escalation_id] = {
            "id": escalation_id,
            "reason": reason,
            "context": context,
            "status": "pending",
            "created_at": time.time(),
        }
        self._escalation_timestamps.append(time.time())

        # Notify about the escalation
        await self.notify(
            f"Escalation required: {reason}",
            level="escalation",
        )

    async def resolve_escalation(
        self, escalation_id: str, approved: bool, reason: str = ""
    ) -> bool:
        """Resolve a pending escalation.

        Args:
            escalation_id: The ID of the escalation to resolve.
            approved: Whether the action was approved.
            reason: Optional reason for the decision.

        Returns:
            True if resolved successfully, False if not found.
        """
        if escalation_id not in self._escalations:
            return False

        escalation = self._escalations[escalation_id]
        if escalation.get("status") != "pending":
            return False

        escalation["status"] = "resolved"
        escalation["approved"] = approved
        escalation["resolution_reason"] = reason
        escalation["resolved_at"] = time.time()
        return True

    def record_drift_score(self, score: float) -> None:
        """Record a drift score observation.

        Args:
            score: The drift score (0-100).
        """
        self._drift_scores.append((time.time(), score))
        # Keep only last 100 scores
        if len(self._drift_scores) > 100:
            self._drift_scores = self._drift_scores[-100:]
