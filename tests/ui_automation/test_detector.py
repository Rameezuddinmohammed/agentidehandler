"""Tests for the prompt detector module."""

from __future__ import annotations

import asyncio

import pytest

from kiro_pilot.config.settings import UIConfig
from kiro_pilot.core.event_bus import EventBus
from kiro_pilot.core.models import RiskLevel
from kiro_pilot.ui_automation.base import DetectedPrompt, ElementType, UIElement, WindowInfo
from kiro_pilot.ui_automation.detector import (
    PromptDetector,
    assess_risk_level,
    extract_action_type,
)
from kiro_pilot.ui_automation.mock_backend import MockBackend


class TestRiskAssessment:
    """Tests for risk level assessment from dialog text."""

    def test_high_risk_delete(self) -> None:
        """Delete keywords should be high risk."""
        assert assess_risk_level("Do you want to delete all files?") == RiskLevel.HIGH

    def test_high_risk_network(self) -> None:
        """Network keywords should be high risk."""
        assert assess_risk_level("Allow network access to remote server") == RiskLevel.HIGH

    def test_high_risk_install(self) -> None:
        """Install keywords should be high risk."""
        assert assess_risk_level("Install extension package?") == RiskLevel.HIGH

    def test_high_risk_execute(self) -> None:
        """Execute/run keywords should be high risk."""
        assert assess_risk_level("Run terminal command: rm -rf") == RiskLevel.HIGH

    def test_medium_risk_access(self) -> None:
        """Access keywords should be medium risk."""
        assert assess_risk_level("Grant access to workspace folder") == RiskLevel.MEDIUM

    def test_medium_risk_file(self) -> None:
        """File keywords (without high-risk verbs) should be medium risk."""
        assert assess_risk_level("Access file in project") == RiskLevel.MEDIUM

    def test_low_risk_read(self) -> None:
        """Read/view keywords should be low risk."""
        assert assess_risk_level("Read the current settings") == RiskLevel.LOW

    def test_low_risk_view(self) -> None:
        """View keywords should be low risk."""
        assert assess_risk_level("View project structure") == RiskLevel.LOW

    def test_unknown_defaults_to_medium(self) -> None:
        """Unknown text should default to medium risk."""
        assert assess_risk_level("Something happened") == RiskLevel.MEDIUM

    def test_high_overrides_low(self) -> None:
        """High risk keywords should override low risk keywords."""
        assert assess_risk_level("Read and then delete the file") == RiskLevel.HIGH


class TestActionTypeExtraction:
    """Tests for action type extraction from dialog text."""

    def test_file_write(self) -> None:
        """Should detect file write actions."""
        assert extract_action_type("Write to file config.json") == "file_write"

    def test_file_read(self) -> None:
        """Should detect file read actions."""
        assert extract_action_type("Read file contents") == "file_read"

    def test_file_delete(self) -> None:
        """Should detect delete actions."""
        assert extract_action_type("Delete temporary files") == "file_delete"

    def test_network_access(self) -> None:
        """Should detect network access."""
        assert extract_action_type("Connect to network endpoint") == "network_access"

    def test_package_install(self) -> None:
        """Should detect package installation."""
        assert extract_action_type("Install npm package lodash") == "package_install"

    def test_command_execution(self) -> None:
        """Should detect command execution."""
        assert extract_action_type("Execute build command") == "command_execution"

    def test_terminal(self) -> None:
        """Should detect terminal access."""
        assert extract_action_type("Open terminal session") == "command_execution"

    def test_permission_request(self) -> None:
        """Should detect generic permission requests."""
        assert extract_action_type("Request access to workspace") == "permission_request"

    def test_unknown_action(self) -> None:
        """Should return unknown for unrecognized actions."""
        assert extract_action_type("Something completely different") == "unknown_action"


class TestPromptDetector:
    """Tests for the PromptDetector class."""

    def _make_detector(
        self, backend: MockBackend | None = None, event_bus: EventBus | None = None
    ) -> tuple[PromptDetector, MockBackend]:
        """Create a detector with a mock backend."""
        if backend is None:
            backend = MockBackend()
            backend.add_window()
        config = UIConfig(poll_interval_ms=100)
        detector = PromptDetector(backend=backend, config=config, event_bus=event_bus)
        return detector, backend

    async def test_detect_once_finds_pending_prompts(self) -> None:
        """Should detect pending prompts from the backend."""
        detector, backend = self._make_detector()
        backend.add_pending_prompt(message="Allow file access?")

        requests = await detector.detect_once()
        assert len(requests) == 1
        assert requests[0].source == "ui_prompt_detector"

    async def test_detect_once_no_prompts(self) -> None:
        """Should return empty list when no prompts pending."""
        detector, backend = self._make_detector()

        requests = await detector.detect_once()
        assert len(requests) == 0

    async def test_creates_approval_request_with_correct_risk(self) -> None:
        """Should create approval requests with correct risk levels."""
        detector, backend = self._make_detector()
        backend.add_pending_prompt(message="Delete all project files permanently")

        requests = await detector.detect_once()
        assert len(requests) == 1
        assert requests[0].risk_level == RiskLevel.HIGH
        assert requests[0].action_type == "file_delete"

    async def test_creates_approval_request_low_risk(self) -> None:
        """Should assess low risk for read-only actions."""
        detector, backend = self._make_detector()
        backend.add_pending_prompt(message="Read configuration settings")

        requests = await detector.detect_once()
        assert len(requests) == 1
        assert requests[0].risk_level == RiskLevel.LOW

    async def test_approval_request_context_includes_dialog_text(self) -> None:
        """Should include dialog text in the approval request context."""
        detector, backend = self._make_detector()
        backend.add_pending_prompt(message="Allow network access to api.example.com")

        requests = await detector.detect_once()
        assert requests[0].context["dialog_text"] == "Allow network access to api.example.com"

    async def test_approval_request_context_includes_buttons(self) -> None:
        """Should include button labels in context."""
        detector, backend = self._make_detector()
        backend.add_pending_prompt(
            message="Trust extension?", buttons=["Trust", "Cancel"]
        )

        requests = await detector.detect_once()
        assert requests[0].context["buttons"] == ["Trust", "Cancel"]

    async def test_multiple_prompts_detected(self) -> None:
        """Should detect multiple prompts in sequence."""
        detector, backend = self._make_detector()
        backend.add_pending_prompt(message="View the current settings")
        backend.add_pending_prompt(message="Delete all project data")

        requests = await detector.detect_once()
        assert len(requests) == 2
        assert requests[0].risk_level == RiskLevel.LOW
        assert requests[1].risk_level == RiskLevel.HIGH

    async def test_detected_requests_accumulated(self) -> None:
        """Should accumulate all detected requests."""
        detector, backend = self._make_detector()
        backend.add_pending_prompt(message="Read file")
        await detector.detect_once()
        backend.add_pending_prompt(message="Delete file")
        await detector.detect_once()

        assert len(detector.detected_requests) == 2

    async def test_start_and_stop(self) -> None:
        """Should start and stop the detection loop."""
        detector, backend = self._make_detector()
        backend.add_pending_prompt(message="Read a config file")

        await detector.start()
        assert detector.is_running is True

        # Give it time to detect
        await asyncio.sleep(0.2)

        await detector.stop()
        assert detector.is_running is False
        assert len(detector.detected_requests) >= 1

    async def test_poll_interval_respected(self) -> None:
        """Should respect the configured poll interval."""
        backend = MockBackend()
        backend.add_window()
        # 200ms poll interval
        config = UIConfig(poll_interval_ms=200)
        detector = PromptDetector(backend=backend, config=config)

        await detector.start()
        # After 50ms, the second poll shouldn't have started
        await asyncio.sleep(0.05)
        await detector.stop()
        # The detector ran at least once (immediately)
        assert detector.is_running is False

    async def test_event_bus_notification(self) -> None:
        """Should publish events to the event bus when configured."""
        event_bus = EventBus()
        received_events: list = []

        async def handler(event: object) -> None:
            received_events.append(event)

        event_bus.subscribe("approval_request", handler)
        await event_bus.start()

        detector, backend = self._make_detector(event_bus=event_bus)
        backend.add_pending_prompt(message="Install package webpack")

        await detector.detect_once()

        # Process events
        await asyncio.sleep(0.2)
        await event_bus.stop()

        assert len(received_events) == 1

    async def test_create_approval_request_from_prompt(self) -> None:
        """Should properly create ApprovalRequest from DetectedPrompt."""
        detector, _ = self._make_detector()

        window = WindowInfo(
            handle=1, title="Kiro - Project", process_name="kiro.exe", is_active=True
        )
        dialog = UIElement(
            id="dlg_0",
            name="Dialog",
            element_type=ElementType.DIALOG,
            text="Permission dialog",
        )
        buttons = [
            UIElement(
                id="btn_0",
                name="Allow",
                element_type=ElementType.BUTTON,
                text="Allow",
            ),
            UIElement(
                id="btn_1",
                name="Deny",
                element_type=ElementType.BUTTON,
                text="Deny",
            ),
        ]
        prompt = DetectedPrompt(
            window=window,
            dialog_element=dialog,
            buttons=buttons,
            message_text="Execute terminal command: make build",
        )

        request = detector.create_approval_request(prompt)
        assert request.source == "ui_prompt_detector"
        assert request.action_type == "command_execution"
        assert request.risk_level == RiskLevel.HIGH
        assert request.context["window_title"] == "Kiro - Project"
