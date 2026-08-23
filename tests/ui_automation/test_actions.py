"""Tests for the action executor module."""

from __future__ import annotations

import pytest

from kiro_pilot.config.settings import UIConfig
from kiro_pilot.core.models import ApprovalDecision
from kiro_pilot.ui_automation.actions import ActionExecutor
from kiro_pilot.ui_automation.base import DetectedPrompt, ElementType, UIElement, WindowInfo
from kiro_pilot.ui_automation.mock_backend import MockBackend


def _make_prompt(
    message: str = "Allow file access?",
    buttons: list[str] | None = None,
) -> DetectedPrompt:
    """Create a test DetectedPrompt."""
    if buttons is None:
        buttons = ["Allow", "Deny"]

    window = WindowInfo(
        handle=1, title="Kiro - Test", process_name="kiro.exe", is_active=True
    )
    dialog = UIElement(
        id="dlg_0",
        name="Dialog",
        element_type=ElementType.DIALOG,
        text=message,
    )
    button_elements = [
        UIElement(
            id=f"btn_{i}",
            name=text,
            element_type=ElementType.BUTTON,
            text=text,
            is_enabled=True,
            parent_id="dlg_0",
        )
        for i, text in enumerate(buttons)
    ]
    return DetectedPrompt(
        window=window,
        dialog_element=dialog,
        buttons=button_elements,
        message_text=message,
    )


class TestActionExecutorApproved:
    """Tests for approved actions (clicks Allow button)."""

    async def test_approved_clicks_allow_button(self) -> None:
        """Should click the Allow button when decision is approved."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=True, reason="Auto-approved")
        prompt = _make_prompt()

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.action_taken == "approve"
        assert result.element_clicked == "Allow"
        assert len(backend.click_records) == 1
        assert backend.click_records[0].element.text == "Allow"

    async def test_approved_clicks_yes_button(self) -> None:
        """Should click Yes button as an approve action."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=True, reason="Approved")
        prompt = _make_prompt(buttons=["Yes", "No"])

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.element_clicked == "Yes"

    async def test_approved_clicks_trust_button(self) -> None:
        """Should click Trust button as an approve action."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=True, reason="Approved")
        prompt = _make_prompt(buttons=["Trust", "Cancel"])

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.element_clicked == "Trust"


class TestActionExecutorDenied:
    """Tests for denied actions (clicks Deny button)."""

    async def test_denied_clicks_deny_button(self) -> None:
        """Should click the Deny button when decision is denied."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=False, reason="Denied by rule")
        prompt = _make_prompt()

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.action_taken == "deny"
        assert result.element_clicked == "Deny"
        assert len(backend.click_records) == 1
        assert backend.click_records[0].element.text == "Deny"

    async def test_denied_clicks_no_button(self) -> None:
        """Should click No button as a deny action."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=False, reason="Denied")
        prompt = _make_prompt(buttons=["Yes", "No"])

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.element_clicked == "No"

    async def test_denied_clicks_cancel_button(self) -> None:
        """Should click Cancel button as a deny action."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=False, reason="Denied")
        prompt = _make_prompt(buttons=["OK", "Cancel"])

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.element_clicked == "Cancel"


class TestActionExecutorEscalated:
    """Tests for escalated actions (does nothing)."""

    async def test_escalated_does_nothing(self) -> None:
        """Should not click any button when escalated."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(
            approved=False, reason="Needs human review", escalated=True
        )
        prompt = _make_prompt()

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.action_taken == "escalated"
        assert result.element_clicked is None
        assert result.attempts == 0
        assert len(backend.click_records) == 0

    async def test_escalated_logged_in_action_log(self) -> None:
        """Should record escalation in the action log."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(
            approved=False, reason="Escalated", escalated=True
        )
        prompt = _make_prompt()

        await executor.execute(decision, prompt)

        assert len(executor.action_log) == 1
        assert executor.action_log[0].action_taken == "escalated"


class TestActionExecutorRetry:
    """Tests for retry logic on click failure."""

    async def test_retries_on_failure(self) -> None:
        """Should retry clicking when the first attempt fails."""
        backend = MockBackend()
        backend.add_window()
        # Fail first 2 attempts, succeed on 3rd
        backend.set_click_failure(should_fail=True, max_failures=2)
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(
            backend=backend, config=config, max_retries=3, backoff_base=0.01
        )

        decision = ApprovalDecision(approved=True, reason="Approved")
        prompt = _make_prompt()

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.attempts == 3
        assert len(backend.click_records) == 3

    async def test_fails_after_max_retries(self) -> None:
        """Should report failure after exhausting all retries."""
        backend = MockBackend()
        backend.add_window()
        backend.set_click_failure(should_fail=True)  # Always fails
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(
            backend=backend, config=config, max_retries=3, backoff_base=0.01
        )

        decision = ApprovalDecision(approved=True, reason="Approved")
        prompt = _make_prompt()

        result = await executor.execute(decision, prompt)

        assert result.success is False
        assert result.attempts == 3
        assert result.error is not None
        assert "3 attempts" in result.error

    async def test_single_attempt_success(self) -> None:
        """Should succeed on first attempt when no failures."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=True, reason="Approved")
        prompt = _make_prompt()

        result = await executor.execute(decision, prompt)

        assert result.success is True
        assert result.attempts == 1


class TestActionExecutorScreenshots:
    """Tests for screenshot capture before and after actions."""

    async def test_screenshots_taken_when_configured(self) -> None:
        """Should take screenshots when screenshot_on_action is True."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=True)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=True, reason="Approved")
        prompt = _make_prompt()

        result = await executor.execute(decision, prompt)

        assert result.screenshot_before is not None
        assert result.screenshot_after is not None

    async def test_no_screenshots_when_disabled(self) -> None:
        """Should not take screenshots when screenshot_on_action is False."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=True, reason="Approved")
        prompt = _make_prompt()

        result = await executor.execute(decision, prompt)

        assert result.screenshot_before is None
        assert result.screenshot_after is None


class TestActionExecutorNoButton:
    """Tests for when no matching button is found."""

    async def test_no_allow_button_available(self) -> None:
        """Should fail gracefully when no matching approve button found."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=True, reason="Approved")
        # Buttons that don't match any allow pattern
        prompt = _make_prompt(buttons=["Submit", "Close"])

        result = await executor.execute(decision, prompt)

        assert result.success is False
        assert result.error is not None
        assert "No matching approve button" in result.error
        assert len(backend.click_records) == 0

    async def test_no_deny_button_available(self) -> None:
        """Should fail gracefully when no matching deny button found."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        decision = ApprovalDecision(approved=False, reason="Denied")
        # Buttons that don't match any deny pattern
        prompt = _make_prompt(buttons=["Submit", "Next"])

        result = await executor.execute(decision, prompt)

        assert result.success is False
        assert result.error is not None
        assert "No matching deny button" in result.error


class TestActionExecutorStats:
    """Tests for execution statistics."""

    async def test_execution_stats(self) -> None:
        """Should track action statistics correctly."""
        backend = MockBackend()
        backend.add_window()
        config = UIConfig(screenshot_on_action=False)
        executor = ActionExecutor(backend=backend, config=config)

        # Execute multiple actions
        prompt = _make_prompt()

        await executor.execute(
            ApprovalDecision(approved=True, reason="OK"), prompt
        )
        await executor.execute(
            ApprovalDecision(approved=False, reason="Denied"), prompt
        )
        await executor.execute(
            ApprovalDecision(approved=False, reason="Escalate", escalated=True),
            prompt,
        )

        stats = await executor.get_execution_stats()
        assert stats["total_actions"] == 3
        assert stats["successful"] == 3
        assert stats["approved"] == 1
        assert stats["denied"] == 1
        assert stats["escalated"] == 1
