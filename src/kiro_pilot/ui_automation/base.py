"""Abstract base class for UI automation backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ElementType(StrEnum):
    """Types of UI elements that can be detected."""

    BUTTON = "button"
    DIALOG = "dialog"
    TEXT = "text"
    NOTIFICATION = "notification"
    INPUT = "input"


@dataclass
class WindowInfo:
    """Information about a detected window."""

    handle: int
    title: str
    process_name: str
    is_active: bool


@dataclass
class UIElement:
    """A UI element detected in a window."""

    id: str
    name: str
    element_type: ElementType
    text: str = ""
    bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
    is_enabled: bool = True
    parent_id: str | None = None


@dataclass
class DetectedPrompt:
    """A permission prompt detected in the UI."""

    window: WindowInfo
    dialog_element: UIElement
    buttons: list[UIElement] = field(default_factory=list)
    message_text: str = ""


class UIAutomationBackend(ABC):
    """Abstract base class for UI automation backends.

    Implements the IUIAutomation interface with concrete type signatures.
    """

    @abstractmethod
    async def find_window(self, title_pattern: str) -> WindowInfo | None:
        """Find a window matching the title pattern.

        Args:
            title_pattern: Regex pattern to match against window titles.

        Returns:
            WindowInfo if found, None otherwise.
        """
        ...

    @abstractmethod
    async def get_window_elements(self, window: WindowInfo) -> list[UIElement]:
        """Get all UI elements in a window.

        Args:
            window: The window to inspect.

        Returns:
            List of UI elements found in the window.
        """
        ...

    @abstractmethod
    async def click_element(self, element: UIElement) -> bool:
        """Click a UI element.

        Args:
            element: The element to click.

        Returns:
            True if the click was successful, False otherwise.
        """
        ...

    @abstractmethod
    async def read_element_text(self, element: UIElement) -> str:
        """Read the text content of a UI element.

        Args:
            element: The element to read text from.

        Returns:
            The text content of the element.
        """
        ...

    @abstractmethod
    async def watch_for_prompts(
        self, patterns: list[str]
    ) -> AsyncGenerator[DetectedPrompt, None]:
        """Watch for permission prompts matching the given patterns.

        Args:
            patterns: List of text patterns to look for in dialogs.

        Yields:
            DetectedPrompt instances as they are found.
        """
        ...
        # Make this a proper async generator
        yield  # type: ignore[misc]  # pragma: no cover

    @abstractmethod
    async def take_screenshot(self, window: WindowInfo) -> bytes:
        """Take a screenshot of a window.

        Args:
            window: The window to capture.

        Returns:
            Screenshot image data as PNG bytes.
        """
        ...

    @abstractmethod
    async def get_screen_state(self) -> dict[str, Any]:
        """Get the current screen state including visible elements.

        Returns:
            Dictionary with screen state information.
        """
        ...
