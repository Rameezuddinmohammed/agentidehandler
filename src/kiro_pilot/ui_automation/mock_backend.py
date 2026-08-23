"""Mock UI automation backend for testing and non-Windows development.

Simulates dialog appearances, records interactions, and supports
scripted test scenarios where dialogs appear in sequence.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

from kiro_pilot.ui_automation.base import (
    DetectedPrompt,
    ElementType,
    UIAutomationBackend,
    UIElement,
    WindowInfo,
)


@dataclass
class ClickRecord:
    """Record of a click action performed on an element."""

    element: UIElement
    timestamp: float = 0.0
    success: bool = True


@dataclass
class MockWindow:
    """A simulated window for the mock backend."""

    handle: int = 1
    title: str = "Kiro - Test Project"
    process_name: str = "kiro.exe"
    is_active: bool = True
    elements: list[UIElement] = field(default_factory=list)


class MockBackend(UIAutomationBackend):
    """Mock UI automation backend for testing.

    Supports:
    - Configurable windows and elements
    - Queued prompts that appear in sequence
    - Recording of all click interactions
    - Configurable click success/failure
    - Screenshot simulation
    """

    def __init__(self) -> None:
        """Initialize the mock backend."""
        self._windows: list[MockWindow] = []
        self._pending_prompts: list[DetectedPrompt] = []
        self._click_records: list[ClickRecord] = []
        self._click_should_fail: bool = False
        self._fail_count: int = 0
        self._max_failures: int = 0
        self._screenshot_data: bytes = b"PNG_MOCK_SCREENSHOT_DATA"

    @property
    def click_records(self) -> list[ClickRecord]:
        """Get the list of recorded click actions."""
        return list(self._click_records)

    @property
    def pending_prompts(self) -> list[DetectedPrompt]:
        """Get the list of pending prompts."""
        return list(self._pending_prompts)

    def add_window(self, window: MockWindow | None = None) -> MockWindow:
        """Add a simulated window.

        Args:
            window: Window to add. If None, creates a default Kiro window.

        Returns:
            The added window.
        """
        if window is None:
            window = MockWindow()
        self._windows.append(window)
        return window

    def add_pending_prompt(
        self,
        message: str = "Allow file access?",
        buttons: list[str] | None = None,
        window: MockWindow | None = None,
    ) -> DetectedPrompt:
        """Add a pending prompt that will be detected.

        Args:
            message: The dialog message text.
            buttons: Button labels. Defaults to ["Allow", "Deny"].
            window: Window the prompt belongs to. Uses first window if None.

        Returns:
            The created DetectedPrompt.
        """
        if buttons is None:
            buttons = ["Allow", "Deny"]

        if window is None:
            if not self._windows:
                window = self.add_window()
            else:
                window = self._windows[0]

        window_info = WindowInfo(
            handle=window.handle,
            title=window.title,
            process_name=window.process_name,
            is_active=window.is_active,
        )

        dialog_element = UIElement(
            id="dialog_0",
            name="PermissionDialog",
            element_type=ElementType.DIALOG,
            text=message,
            bounds=(100, 100, 400, 300),
            is_enabled=True,
        )

        button_elements = [
            UIElement(
                id=f"button_{i}",
                name=btn_text,
                element_type=ElementType.BUTTON,
                text=btn_text,
                bounds=(100 + i * 100, 250, 180 + i * 100, 280),
                is_enabled=True,
                parent_id="dialog_0",
            )
            for i, btn_text in enumerate(buttons)
        ]

        prompt = DetectedPrompt(
            window=window_info,
            dialog_element=dialog_element,
            buttons=button_elements,
            message_text=message,
        )
        self._pending_prompts.append(prompt)
        return prompt

    def set_click_failure(self, should_fail: bool = True, max_failures: int = 0) -> None:
        """Configure click behavior for testing retry logic.

        Args:
            should_fail: Whether clicks should fail.
            max_failures: Number of failures before succeeding (0 = always fail).
        """
        self._click_should_fail = should_fail
        self._fail_count = 0
        self._max_failures = max_failures

    def set_screenshot_data(self, data: bytes) -> None:
        """Set the screenshot data to return.

        Args:
            data: PNG bytes to return from take_screenshot.
        """
        self._screenshot_data = data

    async def find_window(self, title_pattern: str) -> WindowInfo | None:
        """Find a simulated window matching the title pattern."""
        pattern = re.compile(title_pattern)
        for window in self._windows:
            if pattern.search(window.title):
                return WindowInfo(
                    handle=window.handle,
                    title=window.title,
                    process_name=window.process_name,
                    is_active=window.is_active,
                )
        return None

    async def get_window_elements(self, window: WindowInfo) -> list[UIElement]:
        """Get elements from the simulated window."""
        for mock_window in self._windows:
            if mock_window.handle == window.handle:
                return list(mock_window.elements)
        return []

    async def click_element(self, element: UIElement) -> bool:
        """Click a simulated element, recording the interaction."""
        import time

        # Determine if this click should fail
        success = True
        if self._click_should_fail:
            if self._max_failures == 0 or self._fail_count < self._max_failures:
                success = False
                self._fail_count += 1
            else:
                success = True

        record = ClickRecord(
            element=element,
            timestamp=time.time(),
            success=success,
        )
        self._click_records.append(record)
        return success

    async def read_element_text(self, element: UIElement) -> str:
        """Read text from a simulated element."""
        return element.text

    async def watch_for_prompts(
        self, patterns: list[str]
    ) -> AsyncGenerator[DetectedPrompt, None]:
        """Yield pending prompts one at a time.

        Each call to watch_for_prompts yields prompts from the pending queue.
        Prompts are removed from the queue once yielded.
        """
        while self._pending_prompts:
            prompt = self._pending_prompts.pop(0)
            yield prompt
            # Small delay to simulate polling
            await asyncio.sleep(0.01)

    async def take_screenshot(self, window: WindowInfo) -> bytes:
        """Return simulated screenshot data."""
        return self._screenshot_data

    async def get_screen_state(self) -> dict[str, Any]:
        """Get the simulated screen state."""
        if not self._windows:
            return {"window_found": False, "elements": []}

        window = self._windows[0]
        return {
            "window_found": True,
            "window_title": window.title,
            "window_active": window.is_active,
            "element_count": len(window.elements),
            "elements": [
                {
                    "id": e.id,
                    "name": e.name,
                    "type": e.element_type,
                    "text": e.text,
                    "enabled": e.is_enabled,
                }
                for e in window.elements
            ],
        }
