"""Integration tests for the Orchestrator class."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kiro_pilot.config.settings import Settings
from kiro_pilot.core.event_bus import (
    ApprovalRequestEvent,
    DriftDetectedEvent,
    EscalationEvent,
)
from kiro_pilot.orchestrator import Orchestrator


@pytest.fixture
def settings() -> Settings:
    """Create default settings for testing."""
    return Settings()


@pytest.fixture
def orchestrator(settings: Settings) -> Orchestrator:
    """Create an orchestrator instance for testing."""
    with patch("kiro_pilot.orchestrator.Embedder") as mock_embedder:
        mock_embedder.return_value = MagicMock()
        orch = Orchestrator(settings)
    return orch


class TestOrchestratorInit:
    """Tests for orchestrator initialization."""

    def test_creates_all_components(self, orchestrator: Orchestrator) -> None:
        """Orchestrator creates all required component instances."""
        assert orchestrator.event_bus is not None
        assert orchestrator.approval_engine is not None
        assert orchestrator.context_store is not None
        assert orchestrator.drift_analyzer is not None
        assert orchestrator.notifier is not None
        assert orchestrator.dashboard_app is not None

    def test_initial_state(self, orchestrator: Orchestrator) -> None:
        """Orchestrator starts in stopped, unpaused state."""
        assert orchestrator.is_running is False
        assert orchestrator.is_paused is False
        assert orchestrator.uptime == 0.0

    def test_config_accessible(self, orchestrator: Orchestrator, settings: Settings) -> None:
        """Configuration is accessible through the orchestrator."""
        assert orchestrator.config is settings


class TestOrchestratorLifecycle:
    """Tests for start/stop lifecycle."""

    async def test_start_sets_running(self, orchestrator: Orchestrator) -> None:
        """Starting the orchestrator sets is_running to True."""
        await orchestrator.start()
        try:
            assert orchestrator.is_running is True
            assert orchestrator.uptime > 0.0
        finally:
            await orchestrator.stop()

    async def test_stop_sets_not_running(self, orchestrator: Orchestrator) -> None:
        """Stopping the orchestrator sets is_running to False."""
        await orchestrator.start()
        await orchestrator.stop()
        assert orchestrator.is_running is False

    async def test_start_idempotent(self, orchestrator: Orchestrator) -> None:
        """Calling start twice does not raise or double-init."""
        await orchestrator.start()
        try:
            await orchestrator.start()  # Should not error
            assert orchestrator.is_running is True
        finally:
            await orchestrator.stop()

    async def test_stop_idempotent(self, orchestrator: Orchestrator) -> None:
        """Calling stop twice does not raise."""
        await orchestrator.start()
        await orchestrator.stop()
        await orchestrator.stop()  # Should not error
        assert orchestrator.is_running is False


class TestPauseResume:
    """Tests for pause/resume functionality."""

    def test_pause_sets_paused(self, orchestrator: Orchestrator) -> None:
        """Pausing sets is_paused to True."""
        orchestrator.pause()
        assert orchestrator.is_paused is True

    def test_resume_clears_paused(self, orchestrator: Orchestrator) -> None:
        """Resuming clears is_paused."""
        orchestrator.pause()
        orchestrator.resume()
        assert orchestrator.is_paused is False


class TestEventRouting:
    """Tests for event routing between components."""

    async def test_approval_request_routed(self, orchestrator: Orchestrator) -> None:
        """ApprovalRequestEvent is routed to the approval engine."""
        await orchestrator.start()
        try:
            event = ApprovalRequestEvent(
                source="test",
                action_type="file_write",
                context={"file": "test.py"},
                risk_level="low",
            )
            await orchestrator.event_bus.publish_and_process(event)

            # Check that history recorded the decision
            entries = orchestrator.approval_engine.history.get_recent(1)
            assert len(entries) == 1
        finally:
            await orchestrator.stop()

    async def test_paused_skips_approval(self, orchestrator: Orchestrator) -> None:
        """When paused, approval requests are skipped."""
        await orchestrator.start()
        try:
            orchestrator.pause()
            event = ApprovalRequestEvent(
                source="test",
                action_type="file_write",
                context={},
                risk_level="low",
            )
            await orchestrator.event_bus.publish_and_process(event)

            entries = orchestrator.approval_engine.history.get_recent(1)
            assert len(entries) == 0
        finally:
            await orchestrator.stop()

    async def test_drift_event_notifies(self, orchestrator: Orchestrator) -> None:
        """DriftDetectedEvent triggers a notification."""
        await orchestrator.start()
        try:
            event = DriftDetectedEvent(
                severity="significant",
                description="Test drift detected",
                planned="Feature A",
                actual="Feature B",
                metadata={"drift_score": 65.0},
            )
            await orchestrator.event_bus.publish_and_process(event)

            notifications = orchestrator.notifier.notifications
            assert len(notifications) >= 1
            assert "drift" in notifications[-1]["message"].lower()
        finally:
            await orchestrator.stop()

    async def test_escalation_event_handled(self, orchestrator: Orchestrator) -> None:
        """EscalationEvent triggers escalation through notifier."""
        await orchestrator.start()
        try:
            event = EscalationEvent(
                reason="High risk action",
                urgency="high",
                context={"action": "delete_all"},
            )
            await orchestrator.event_bus.publish_and_process(event)

            # Should have created a pending escalation
            escalations = orchestrator.notifier.pending_escalations
            assert len(escalations) >= 1
        finally:
            await orchestrator.stop()


class TestStats:
    """Tests for statistics gathering."""

    async def test_stats_returns_dict(self, orchestrator: Orchestrator) -> None:
        """Stats returns a dictionary with expected keys."""
        await orchestrator.start()
        try:
            result = await orchestrator.stats()
            assert "uptime_seconds" in result
            assert "is_running" in result
            assert "is_paused" in result
            assert "events_processed" in result
            assert "approval" in result
            assert "actions" in result
            assert "notifications" in result
        finally:
            await orchestrator.stop()


class TestGracefulShutdown:
    """Tests for graceful shutdown behavior."""

    async def test_shutdown_cancels_tasks(self, orchestrator: Orchestrator) -> None:
        """Stopping cancels all background tasks."""
        await orchestrator.start()
        assert len(orchestrator._tasks) > 0
        await orchestrator.stop()
        assert len(orchestrator._tasks) == 0
