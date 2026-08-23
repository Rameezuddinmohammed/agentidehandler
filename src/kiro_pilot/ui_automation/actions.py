"""Action executor for performing UI actions based on approval decisions."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from kiro_pilot.config.settings import UIConfig
from kiro_pilot.core.models import ApprovalDecision
from kiro_pilot.ui_automation.base import DetectedPrompt, UIAutomationBackend, UIElement

logger = logging.getLogger(__name__)

# Patterns for identifying approve/deny buttons
ALLOW_BUTTON_PATTERNS = re.compile(r"(?i)^(allow|yes|trust|accept|ok|approve)$")
DENY_BUTTON_PATTERNS = re.compile(r"(?i)^(deny|no|cancel|reject|block|dismiss)$")

# Retry configuration
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_BASE = 0.5  # seconds


@dataclass
class ActionResult:
    """Result of executing a UI action."""

    success: bool
    action_taken: str
    element_clicked: str | None = None
    attempts: int = 1
    screenshot_before: bytes | None = None
    screenshot_after: bytes | None = None
    error: str | None = None
    timestamp: float = field(default_factory=time.time)


class ActionExecutor:
    """Executes UI actions based on ApprovalDecision results.

    Given an ApprovalDecision and a DetectedPrompt:
    - If approved: clicks the Allow/Yes/Trust button
    - If denied: clicks the Deny/No/Cancel button
    - If escalated: does nothing (waits for human)

    Features:
    - Retry logic with exponential backoff for timing-sensitive UI interactions
    - Screenshots before and after action (if configured)
    - Full action logging for audit trail
    """

    def __init__(
        self,
        backend: UIAutomationBackend,
        config: UIConfig,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
    ) -> None:
        """Initialize the action executor.

        Args:
            backend: UI automation backend for performing clicks.
            config: UI configuration.
            max_retries: Maximum number of retry attempts.
            backoff_base: Base delay for exponential backoff (seconds).
        """
        self._backend = backend
        self._config = config
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._action_log: list[ActionResult] = []

    @property
    def action_log(self) -> list[ActionResult]:
        """Get the log of all executed actions."""
        return list(self._action_log)

    def _find_button(
        self, buttons: list[UIElement], pattern: re.Pattern[str]
    ) -> UIElement | None:
        """Find a button matching the given pattern.

        Args:
            buttons: List of button elements to search.
            pattern: Regex pattern to match against button text.

        Returns:
            The matching UIElement, or None.
        """
        for button in buttons:
            if pattern.match(button.text):
                return button
        return None

    async def execute(
        self, decision: ApprovalDecision, prompt: DetectedPrompt
    ) -> ActionResult:
        """Execute a UI action based on the approval decision.

        Args:
            decision: The approval decision (approved, denied, or escalated).
            prompt: The detected prompt with button elements.

        Returns:
            ActionResult describing what happened.
        """
        # Handle escalation - do nothing
        if decision.escalated:
            result = ActionResult(
                success=True,
                action_taken="escalated",
                element_clicked=None,
                attempts=0,
            )
            self._action_log.append(result)
            logger.info(
                "Action escalated to human review: %s", decision.reason
            )
            return result

        # Determine which button to click
        if decision.approved:
            target_button = self._find_button(
                prompt.buttons, ALLOW_BUTTON_PATTERNS
            )
            action_type = "approve"
        else:
            target_button = self._find_button(
                prompt.buttons, DENY_BUTTON_PATTERNS
            )
            action_type = "deny"

        if target_button is None:
            result = ActionResult(
                success=False,
                action_taken=action_type,
                element_clicked=None,
                attempts=0,
                error=f"No matching {action_type} button found in dialog",
            )
            self._action_log.append(result)
            logger.warning(
                "No %s button found for prompt: %s",
                action_type,
                prompt.message_text,
            )
            return result

        # Take screenshot before action if configured
        screenshot_before: bytes | None = None
        if self._config.screenshot_on_action:
            try:
                screenshot_before = await self._backend.take_screenshot(prompt.window)
            except Exception:
                logger.exception("Failed to take pre-action screenshot")

        # Execute click with retry logic
        success = False
        attempts = 0

        for attempt in range(self._max_retries):
            attempts = attempt + 1
            try:
                success = await self._backend.click_element(target_button)
                if success:
                    break
            except Exception:
                logger.exception(
                    "Click attempt %d failed for button: %s",
                    attempts,
                    target_button.text,
                )

            # Exponential backoff before retry
            if attempt < self._max_retries - 1:
                backoff = self._backoff_base * (2**attempt)
                await asyncio.sleep(backoff)

        # Take screenshot after action if configured
        screenshot_after: bytes | None = None
        if self._config.screenshot_on_action and success:
            try:
                screenshot_after = await self._backend.take_screenshot(prompt.window)
            except Exception:
                logger.exception("Failed to take post-action screenshot")

        result = ActionResult(
            success=success,
            action_taken=action_type,
            element_clicked=target_button.text,
            attempts=attempts,
            screenshot_before=screenshot_before,
            screenshot_after=screenshot_after,
            error=None if success else f"Failed after {attempts} attempts",
        )
        self._action_log.append(result)

        if success:
            logger.info(
                "Successfully clicked '%s' button after %d attempt(s)",
                target_button.text,
                attempts,
            )
        else:
            logger.warning(
                "Failed to click '%s' button after %d attempt(s)",
                target_button.text,
                attempts,
            )

        return result

    async def get_execution_stats(self) -> dict[str, Any]:
        """Get statistics about executed actions.

        Returns:
            Dictionary with action execution statistics.
        """
        total = len(self._action_log)
        successful = sum(1 for r in self._action_log if r.success)
        escalated = sum(
            1 for r in self._action_log if r.action_taken == "escalated"
        )
        approved = sum(
            1 for r in self._action_log if r.action_taken == "approve" and r.success
        )
        denied = sum(
            1 for r in self._action_log if r.action_taken == "deny" and r.success
        )

        return {
            "total_actions": total,
            "successful": successful,
            "failed": total - successful,
            "escalated": escalated,
            "approved": approved,
            "denied": denied,
        }
