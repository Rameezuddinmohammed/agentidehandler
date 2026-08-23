"""Permission prompt detector that monitors for UI dialogs."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from kiro_pilot.config.settings import UIConfig
from kiro_pilot.core.event_bus import EventBus
from kiro_pilot.core.models import ApprovalRequest, RiskLevel
from kiro_pilot.ui_automation.base import DetectedPrompt, UIAutomationBackend

logger = logging.getLogger(__name__)

# Keywords that indicate high risk actions
HIGH_RISK_KEYWORDS = re.compile(
    r"(?i)\b(delete|remove|install|execute|run|network|internet|sudo|admin|system|write|modify|terminal)\b"
)

# Keywords that indicate medium risk actions
MEDIUM_RISK_KEYWORDS = re.compile(
    r"(?i)\b(access|permission|allow|file|folder|directory|create|update|change)\b"
)

# Keywords that indicate low risk actions
LOW_RISK_KEYWORDS = re.compile(
    r"(?i)\b(read|view|list|show|display|open|check|inspect)\b"
)


def assess_risk_level(text: str) -> RiskLevel:
    """Assess the risk level of an action based on dialog text content.

    Analyzes keywords in the dialog text to determine risk level.
    Higher risk keywords take precedence.

    Args:
        text: The dialog or action text to analyze.

    Returns:
        RiskLevel indicating the assessed risk.
    """
    if HIGH_RISK_KEYWORDS.search(text):
        return RiskLevel.HIGH
    if MEDIUM_RISK_KEYWORDS.search(text):
        return RiskLevel.MEDIUM
    if LOW_RISK_KEYWORDS.search(text):
        return RiskLevel.LOW
    # Default to medium if no keywords match
    return RiskLevel.MEDIUM


def extract_action_type(text: str) -> str:
    """Extract the action type from dialog text.

    Tries to identify what kind of action is being requested
    from the dialog message.

    Args:
        text: The dialog message text.

    Returns:
        A string describing the action type.
    """
    text_lower = text.lower()

    if "file" in text_lower and ("write" in text_lower or "modify" in text_lower):
        return "file_write"
    if "file" in text_lower and "read" in text_lower:
        return "file_read"
    if "delete" in text_lower or "remove" in text_lower:
        return "file_delete"
    if "network" in text_lower or "internet" in text_lower:
        return "network_access"
    if "install" in text_lower:
        return "package_install"
    if "execute" in text_lower or "run" in text_lower or "terminal" in text_lower:
        return "command_execution"
    if "permission" in text_lower or "access" in text_lower:
        return "permission_request"

    return "unknown_action"


class PromptDetector:
    """Continuously polls for permission prompts in the Kiro/VS Code window.

    When a dialog is detected:
    1. Extracts the action being requested from dialog text
    2. Determines risk level from content analysis
    3. Creates an ApprovalRequest with the extracted info
    4. Publishes it to the event bus for the approval engine

    The detector runs as an async task that can be started and stopped.
    """

    def __init__(
        self,
        backend: UIAutomationBackend,
        config: UIConfig,
        event_bus: EventBus | None = None,
    ) -> None:
        """Initialize the prompt detector.

        Args:
            backend: UI automation backend to use for detection.
            config: UI configuration with poll interval and patterns.
            event_bus: Event bus for publishing approval requests.
        """
        self._backend = backend
        self._config = config
        self._event_bus = event_bus
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._detected_requests: list[ApprovalRequest] = []
        self._watch_patterns: list[str] = [
            "allow",
            "deny",
            "trust",
            "permission",
            "access",
        ]

    @property
    def detected_requests(self) -> list[ApprovalRequest]:
        """Get the list of detected approval requests."""
        return list(self._detected_requests)

    @property
    def is_running(self) -> bool:
        """Check if the detector is currently running."""
        return self._running

    def create_approval_request(self, prompt: DetectedPrompt) -> ApprovalRequest:
        """Create an ApprovalRequest from a detected prompt.

        Args:
            prompt: The detected permission prompt.

        Returns:
            ApprovalRequest with extracted information.
        """
        message_text = prompt.message_text
        action_type = extract_action_type(message_text)
        risk_level = assess_risk_level(message_text)

        context: dict[str, Any] = {
            "dialog_text": message_text,
            "window_title": prompt.window.title,
            "buttons": [btn.text for btn in prompt.buttons],
        }

        request = ApprovalRequest(
            source="ui_prompt_detector",
            action_type=action_type,
            context=context,
            risk_level=risk_level,
        )

        return request

    async def detect_once(self) -> list[ApprovalRequest]:
        """Perform a single detection cycle.

        Returns:
            List of ApprovalRequests created from detected prompts.
        """
        requests: list[ApprovalRequest] = []

        async for prompt in self._backend.watch_for_prompts(self._watch_patterns):
            request = self.create_approval_request(prompt)
            requests.append(request)
            self._detected_requests.append(request)

            if self._event_bus:
                from kiro_pilot.core.event_bus import ApprovalRequestEvent

                event = ApprovalRequestEvent(
                    source=request.source,
                    action_type=request.action_type,
                    context=request.context,
                    risk_level=request.risk_level.value,
                )
                await self._event_bus.publish(event)

            logger.info(
                "Detected permission prompt: action=%s, risk=%s",
                request.action_type,
                request.risk_level,
            )

        return requests

    async def start(self) -> None:
        """Start the prompt detection loop."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        """Main detection loop."""
        poll_interval = self._config.poll_interval_ms / 1000.0

        while self._running:
            try:
                await self.detect_once()
            except Exception:
                logger.exception("Error in prompt detection loop")

            await asyncio.sleep(poll_interval)

    async def stop(self) -> None:
        """Stop the prompt detection loop."""
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
