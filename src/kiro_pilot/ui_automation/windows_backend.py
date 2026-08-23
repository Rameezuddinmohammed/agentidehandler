"""Windows-specific UI automation backend using pywinauto.

This module requires Windows and pywinauto to function.
It uses the UIA (UI Automation) backend for modern Electron-based apps
like VS Code and Kiro.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncGenerator
from typing import Any

from kiro_pilot.ui_automation.base import (
    DetectedPrompt,
    ElementType,
    UIAutomationBackend,
    UIElement,
    WindowInfo,
)

try:
    import pywinauto
    from pywinauto import Desktop
    from pywinauto.controls.uiawrapper import UIAWrapper
except ImportError as exc:
    raise RuntimeError(
        "pywinauto requires Windows. Install with: pip install pywinauto"
    ) from exc

logger = logging.getLogger(__name__)

# Button text patterns that indicate permission dialog buttons
ALLOW_PATTERNS = re.compile(r"(?i)^(allow|yes|trust|accept|ok|approve)$")
DENY_PATTERNS = re.compile(r"(?i)^(deny|no|cancel|reject|block|dismiss)$")


class WindowsBackend(UIAutomationBackend):
    """Windows UI automation backend using pywinauto with UIA backend.

    Connects to VS Code/Kiro windows by title pattern and inspects
    the UI tree for permission dialogs.
    """

    def __init__(
        self,
        window_title_pattern: str = r".*(?:Visual Studio Code|Kiro).*",
    ) -> None:
        """Initialize the Windows backend.

        Args:
            window_title_pattern: Regex pattern for finding the target window.
        """
        self._window_title_pattern = window_title_pattern
        self._desktop = Desktop(backend="uia")

    async def find_window(self, title_pattern: str) -> WindowInfo | None:
        """Find a window matching the title pattern."""
        pattern = re.compile(title_pattern)

        def _find() -> WindowInfo | None:
            try:
                windows = self._desktop.windows()
                for win in windows:
                    title = win.window_text()
                    if pattern.search(title):
                        return WindowInfo(
                            handle=win.handle,
                            title=title,
                            process_name=win.process_id().__str__(),
                            is_active=win.is_active(),
                        )
            except Exception:
                logger.exception("Error finding window with pattern: %s", title_pattern)
            return None

        return await asyncio.to_thread(_find)

    async def get_window_elements(self, window: WindowInfo) -> list[UIElement]:
        """Get all UI elements in a window by walking the automation tree."""

        def _get_elements() -> list[UIElement]:
            elements: list[UIElement] = []
            try:
                app = pywinauto.Application(backend="uia").connect(
                    handle=window.handle
                )
                main_window = app.window(handle=window.handle)
                descendants = main_window.descendants()

                for idx, ctrl in enumerate(descendants):
                    element_type = _map_control_type(ctrl.friendly_class_name())
                    element = UIElement(
                        id=f"elem_{window.handle}_{idx}",
                        name=ctrl.friendly_class_name(),
                        element_type=element_type,
                        text=ctrl.window_text(),
                        bounds=_get_bounds(ctrl),
                        is_enabled=ctrl.is_enabled(),
                        parent_id=None,
                    )
                    elements.append(element)
            except Exception:
                logger.exception(
                    "Error getting elements for window: %s", window.title
                )
            return elements

        return await asyncio.to_thread(_get_elements)

    async def click_element(self, element: UIElement) -> bool:
        """Click a UI element using its bounds for targeting."""

        def _click() -> bool:
            try:
                # Re-find the element by its properties
                app = pywinauto.Application(backend="uia")
                # Extract handle from element id
                parts = element.id.split("_")
                if len(parts) >= 3:
                    handle = int(parts[1])
                    app.connect(handle=handle)
                    main_window = app.window(handle=handle)

                    # Find by text match
                    target = main_window.child_window(
                        title=element.text, control_type=element.name
                    )
                    if target.exists():
                        target.click_input()
                        return True
                return False
            except Exception:
                logger.exception("Error clicking element: %s", element.text)
                return False

        return await asyncio.to_thread(_click)

    async def read_element_text(self, element: UIElement) -> str:
        """Read the text content of a UI element."""
        return element.text

    async def watch_for_prompts(
        self, patterns: list[str]
    ) -> AsyncGenerator[DetectedPrompt, None]:
        """Watch for permission prompts in the target window.

        Continuously polls the UI tree looking for dialog elements
        that contain buttons matching allow/deny patterns.
        """
        compiled_patterns = [re.compile(p, re.IGNORECASE) for p in patterns]

        while True:
            window = await self.find_window(self._window_title_pattern)
            if window:
                elements = await self.get_window_elements(window)
                prompt = self._detect_prompt_from_elements(
                    window, elements, compiled_patterns
                )
                if prompt:
                    yield prompt

            await asyncio.sleep(0.5)

    async def take_screenshot(self, window: WindowInfo) -> bytes:
        """Take a screenshot of the specified window."""

        def _capture() -> bytes:
            try:
                app = pywinauto.Application(backend="uia").connect(
                    handle=window.handle
                )
                main_window = app.window(handle=window.handle)
                image = main_window.capture_as_image()
                import io

                buf = io.BytesIO()
                image.save(buf, format="PNG")
                return buf.getvalue()
            except Exception:
                logger.exception("Error taking screenshot of: %s", window.title)
                return b""

        return await asyncio.to_thread(_capture)

    async def get_screen_state(self) -> dict[str, Any]:
        """Get the current screen state."""
        window = await self.find_window(self._window_title_pattern)
        if not window:
            return {"window_found": False, "elements": []}

        elements = await self.get_window_elements(window)
        return {
            "window_found": True,
            "window_title": window.title,
            "window_active": window.is_active,
            "element_count": len(elements),
            "elements": [
                {
                    "id": e.id,
                    "name": e.name,
                    "type": e.element_type,
                    "text": e.text,
                    "enabled": e.is_enabled,
                }
                for e in elements[:50]  # Limit to avoid huge payloads
            ],
        }

    def _detect_prompt_from_elements(
        self,
        window: WindowInfo,
        elements: list[UIElement],
        patterns: list[re.Pattern[str]],
    ) -> DetectedPrompt | None:
        """Detect a permission prompt from the element tree.

        Looks for dialog elements containing allow/deny buttons.
        """
        # Find dialog elements
        dialogs = [e for e in elements if e.element_type == ElementType.DIALOG]

        for dialog in dialogs:
            # Find buttons that match allow/deny patterns
            buttons = [
                e
                for e in elements
                if e.element_type == ElementType.BUTTON
                and (ALLOW_PATTERNS.match(e.text) or DENY_PATTERNS.match(e.text))
            ]

            if not buttons:
                continue

            # Find text elements for the dialog message
            text_elements = [
                e for e in elements if e.element_type == ElementType.TEXT and e.text
            ]
            message_text = " ".join(e.text for e in text_elements[:5])

            # Check if any pattern matches the message
            for pattern in patterns:
                if pattern.search(message_text) or pattern.search(dialog.text):
                    return DetectedPrompt(
                        window=window,
                        dialog_element=dialog,
                        buttons=buttons,
                        message_text=message_text,
                    )

        return None


def _map_control_type(friendly_name: str) -> ElementType:
    """Map pywinauto control type names to ElementType enum."""
    name_lower = friendly_name.lower()
    if "button" in name_lower:
        return ElementType.BUTTON
    elif "dialog" in name_lower or "window" in name_lower:
        return ElementType.DIALOG
    elif "edit" in name_lower or "input" in name_lower or "combobox" in name_lower:
        return ElementType.INPUT
    elif "notification" in name_lower or "toast" in name_lower:
        return ElementType.NOTIFICATION
    else:
        return ElementType.TEXT


def _get_bounds(ctrl: UIAWrapper) -> tuple[int, int, int, int]:
    """Get the bounding rectangle of a control."""
    try:
        rect = ctrl.rectangle()
        return (rect.left, rect.top, rect.right, rect.bottom)
    except Exception:
        return (0, 0, 0, 0)
