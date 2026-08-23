"""UI Automation layer for Kiro Pilot.

Provides platform-specific automation to interact with VS Code/Kiro
permission dialogs. Uses an abstract interface so it can be mocked
on non-Windows platforms.
"""

from kiro_pilot.ui_automation.actions import ActionExecutor
from kiro_pilot.ui_automation.base import (
    ElementType,
    UIAutomationBackend,
    UIElement,
    WindowInfo,
)
from kiro_pilot.ui_automation.detector import PromptDetector
from kiro_pilot.ui_automation.mock_backend import MockBackend

__all__ = [
    "ActionExecutor",
    "ElementType",
    "MockBackend",
    "PromptDetector",
    "UIAutomationBackend",
    "UIElement",
    "WindowInfo",
]
