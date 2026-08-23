"""Tests for the NotificationManager and notification level logic."""

from __future__ import annotations

import time

import pytest

from kiro_pilot.dashboard.notifier import NotificationLevel, NotificationManager


@pytest.fixture
def notifier() -> NotificationManager:
    """Create a NotificationManager with short cooldown for testing."""
    return NotificationManager(
        cooldown_seconds=1.0,
        drift_threshold=50.0,
        escalation_repeat_window=60.0,
    )


class TestNotificationLevelDetermination:
    """Tests for determine_level logic."""

    def test_routine_approval_is_silent(self, notifier: NotificationManager):
        """Routine auto-approvals should be SILENT."""
        level = notifier.determine_level(
            "Auto-approved file write",
            level="info",
            context={"event_type": "approval"},
        )
        assert level == NotificationLevel.SILENT

    def test_info_events_are_silent(self, notifier: NotificationManager):
        """Info-level events should be SILENT."""
        level = notifier.determine_level(
            "Agent started",
            level="info",
            context={},
        )
        assert level == NotificationLevel.SILENT

    def test_drift_above_threshold_is_toast(self, notifier: NotificationManager):
        """Drift detection above threshold should be TOAST."""
        level = notifier.determine_level(
            "Drift detected in module",
            level="warning",
            context={"event_type": "drift_detected", "drift_score": 60.0},
        )
        assert level == NotificationLevel.TOAST

    def test_drift_below_threshold_is_silent(self, notifier: NotificationManager):
        """Drift below threshold should be SILENT."""
        level = notifier.determine_level(
            "Minor drift",
            level="info",
            context={"event_type": "drift_detected", "drift_score": 30.0},
        )
        assert level == NotificationLevel.SILENT

    def test_escalation_is_dashboard(self, notifier: NotificationManager):
        """Escalation events should open DASHBOARD."""
        level = notifier.determine_level(
            "Escalation required",
            level="escalation",
            context={"event_type": "escalation"},
        )
        assert level == NotificationLevel.DASHBOARD

    def test_high_drift_score_is_urgent(self, notifier: NotificationManager):
        """Very high drift score (>80) should be URGENT."""
        level = notifier.determine_level(
            "Critical drift",
            level="warning",
            context={"event_type": "drift_detected", "drift_score": 85.0},
        )
        assert level == NotificationLevel.URGENT

    def test_repeated_escalations_is_urgent(self, notifier: NotificationManager):
        """Repeated escalations within window should escalate to URGENT."""
        # Simulate 3 recent escalations
        now = time.time()
        notifier._escalation_timestamps = [now - 10, now - 5, now - 1]

        level = notifier.determine_level(
            "Another escalation",
            level="escalation",
            context={"event_type": "escalation"},
        )
        assert level == NotificationLevel.URGENT

    def test_warning_level_is_toast(self, notifier: NotificationManager):
        """Warning-level messages should be TOAST."""
        level = notifier.determine_level(
            "Something unusual happened",
            level="warning",
            context={},
        )
        assert level == NotificationLevel.TOAST


class TestCooldownLogic:
    """Tests for notification cooldown behavior."""

    async def test_cooldown_prevents_spam(self, notifier: NotificationManager):
        """Notifications of same level are suppressed during cooldown."""
        # First notification goes through
        await notifier.notify("First drift alert", level="warning")
        assert len(notifier.notifications) == 1

        # Second notification within cooldown is suppressed
        await notifier.notify("Second drift alert", level="warning")
        assert len(notifier.notifications) == 1

    async def test_silent_notifications_bypass_cooldown(
        self, notifier: NotificationManager
    ):
        """SILENT notifications are never suppressed by cooldown."""
        await notifier.notify("Approved action 1", level="info")
        await notifier.notify("Approved action 2", level="info")
        await notifier.notify("Approved action 3", level="info")
        # All SILENT notifications go through
        assert len(notifier.notifications) == 3

    async def test_different_levels_not_affected(self, notifier: NotificationManager):
        """Different notification levels have independent cooldowns."""
        await notifier.notify("Drift detected above threshold", level="warning")
        assert len(notifier.notifications) == 1

        await notifier.notify("Escalation required for action", level="escalation")
        assert len(notifier.notifications) == 2


class TestNotifyMethod:
    """Tests for the notify method."""

    async def test_notify_records_notification(self, notifier: NotificationManager):
        """Notify records the notification in history."""
        await notifier.notify("Test message", level="info")
        assert len(notifier.notifications) == 1
        notification = notifier.notifications[0]
        assert notification["message"] == "Test message"
        assert notification["level"] == "info"
        assert "timestamp" in notification
        assert "notification_level" in notification

    async def test_notify_drift_message(self, notifier: NotificationManager):
        """Drift-related messages get correct notification level."""
        await notifier.notify("Drift detected in codebase", level="warning")
        notification = notifier.notifications[0]
        assert notification["notification_level"] == "toast"


class TestEscalateToHuman:
    """Tests for escalate_to_human method."""

    async def test_escalate_creates_pending(self, notifier: NotificationManager):
        """Escalation creates a pending entry."""
        await notifier.escalate_to_human(
            reason="Critical action needs approval",
            context={"action": "delete_database"},
        )
        assert len(notifier.pending_escalations) == 1

    async def test_escalate_records_timestamp(self, notifier: NotificationManager):
        """Escalation records timestamp for repeat detection."""
        await notifier.escalate_to_human(
            reason="Test",
            context={},
        )
        assert len(notifier._escalation_timestamps) == 1

    async def test_resolve_escalation(self, notifier: NotificationManager):
        """Resolving an escalation marks it as resolved."""
        await notifier.escalate_to_human(
            reason="Needs approval",
            context={"file": "main.py"},
        )
        esc_id = list(notifier.pending_escalations.keys())[0]

        result = await notifier.resolve_escalation(esc_id, approved=True, reason="OK")
        assert result is True
        assert len(notifier.pending_escalations) == 0

    async def test_resolve_nonexistent_escalation(self, notifier: NotificationManager):
        """Resolving non-existent escalation returns False."""
        result = await notifier.resolve_escalation("fake-id", approved=True)
        assert result is False


class TestGetStatus:
    """Tests for get_status method."""

    async def test_get_status_format(self, notifier: NotificationManager):
        """get_status returns correct format."""
        status = await notifier.get_status()
        assert "running" in status
        assert status["running"] is True
        assert "uptime_seconds" in status
        assert "total_notifications" in status
        assert "pending_escalations" in status
        assert "notification_levels" in status

    async def test_get_status_counts_notifications(
        self, notifier: NotificationManager,
    ):
        """get_status correctly counts notifications."""
        await notifier.notify("Test 1", level="info")
        await notifier.notify("Test 2", level="info")

        status = await notifier.get_status()
        assert status["total_notifications"] == 2
