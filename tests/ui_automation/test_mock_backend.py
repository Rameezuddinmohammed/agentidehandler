"""Tests for the mock UI automation backend."""

from __future__ import annotations

import pytest

from kiro_pilot.ui_automation.base import ElementType, UIElement, WindowInfo
from kiro_pilot.ui_automation.mock_backend import MockBackend, MockWindow


class TestMockBackendWindowFinding:
    """Tests for window finding in the mock backend."""

    async def test_find_window_returns_none_when_no_windows(self) -> None:
        """Should return None when no windows are configured."""
        backend = MockBackend()
        result = await backend.find_window(".*Kiro.*")
        assert result is None

    async def test_find_window_matches_by_title_pattern(self) -> None:
        """Should find a window matching the title regex pattern."""
        backend = MockBackend()
        backend.add_window(MockWindow(title="Kiro - My Project"))
        result = await backend.find_window(".*Kiro.*")
        assert result is not None
        assert result.title == "Kiro - My Project"

    async def test_find_window_no_match(self) -> None:
        """Should return None when no window matches the pattern."""
        backend = MockBackend()
        backend.add_window(MockWindow(title="Notepad"))
        result = await backend.find_window(".*Kiro.*")
        assert result is None

    async def test_find_window_returns_window_info(self) -> None:
        """Should return a properly populated WindowInfo."""
        backend = MockBackend()
        backend.add_window(
            MockWindow(
                handle=42,
                title="Visual Studio Code - project",
                process_name="code.exe",
                is_active=True,
            )
        )
        result = await backend.find_window(".*Visual Studio Code.*")
        assert result is not None
        assert result.handle == 42
        assert result.process_name == "code.exe"
        assert result.is_active is True

    async def test_find_window_matches_first(self) -> None:
        """Should return the first matching window."""
        backend = MockBackend()
        backend.add_window(MockWindow(handle=1, title="Kiro - First"))
        backend.add_window(MockWindow(handle=2, title="Kiro - Second"))
        result = await backend.find_window(".*Kiro.*")
        assert result is not None
        assert result.handle == 1


class TestMockBackendElements:
    """Tests for element listing in the mock backend."""

    async def test_get_window_elements_empty(self) -> None:
        """Should return empty list for window with no elements."""
        backend = MockBackend()
        window = backend.add_window()
        window_info = WindowInfo(
            handle=window.handle,
            title=window.title,
            process_name=window.process_name,
            is_active=window.is_active,
        )
        elements = await backend.get_window_elements(window_info)
        assert elements == []

    async def test_get_window_elements_returns_configured(self) -> None:
        """Should return elements configured on the mock window."""
        backend = MockBackend()
        window = backend.add_window()
        window.elements = [
            UIElement(
                id="btn_1",
                name="Allow",
                element_type=ElementType.BUTTON,
                text="Allow",
                is_enabled=True,
            ),
            UIElement(
                id="txt_1",
                name="Message",
                element_type=ElementType.TEXT,
                text="Allow file access?",
                is_enabled=True,
            ),
        ]
        window_info = WindowInfo(
            handle=window.handle,
            title=window.title,
            process_name=window.process_name,
            is_active=window.is_active,
        )
        elements = await backend.get_window_elements(window_info)
        assert len(elements) == 2
        assert elements[0].text == "Allow"
        assert elements[1].element_type == ElementType.TEXT

    async def test_get_window_elements_unknown_handle(self) -> None:
        """Should return empty list for unknown window handle."""
        backend = MockBackend()
        backend.add_window(MockWindow(handle=1))
        window_info = WindowInfo(
            handle=999, title="Unknown", process_name="", is_active=False
        )
        elements = await backend.get_window_elements(window_info)
        assert elements == []


class TestMockBackendDialogQueuing:
    """Tests for dialog/prompt queuing in the mock backend."""

    async def test_add_pending_prompt_creates_prompt(self) -> None:
        """Should add a prompt to the pending queue."""
        backend = MockBackend()
        backend.add_window()
        prompt = backend.add_pending_prompt(message="Allow network access?")
        assert prompt.message_text == "Allow network access?"
        assert len(prompt.buttons) == 2  # Default Allow/Deny

    async def test_add_pending_prompt_custom_buttons(self) -> None:
        """Should support custom button labels."""
        backend = MockBackend()
        backend.add_window()
        prompt = backend.add_pending_prompt(
            message="Trust this extension?",
            buttons=["Trust", "Cancel", "More Info"],
        )
        assert len(prompt.buttons) == 3
        assert prompt.buttons[0].text == "Trust"
        assert prompt.buttons[1].text == "Cancel"
        assert prompt.buttons[2].text == "More Info"

    async def test_watch_for_prompts_yields_pending(self) -> None:
        """Should yield pending prompts when watching."""
        backend = MockBackend()
        backend.add_window()
        backend.add_pending_prompt(message="First prompt")
        backend.add_pending_prompt(message="Second prompt")

        prompts = []
        async for prompt in backend.watch_for_prompts([".*"]):
            prompts.append(prompt)

        assert len(prompts) == 2
        assert prompts[0].message_text == "First prompt"
        assert prompts[1].message_text == "Second prompt"

    async def test_watch_for_prompts_drains_queue(self) -> None:
        """Should remove prompts from queue after yielding."""
        backend = MockBackend()
        backend.add_window()
        backend.add_pending_prompt(message="Only prompt")

        prompts = []
        async for prompt in backend.watch_for_prompts([".*"]):
            prompts.append(prompt)

        assert len(prompts) == 1
        assert len(backend.pending_prompts) == 0

    async def test_watch_for_prompts_empty_queue(self) -> None:
        """Should yield nothing when no prompts are pending."""
        backend = MockBackend()
        backend.add_window()

        prompts = []
        async for prompt in backend.watch_for_prompts([".*"]):
            prompts.append(prompt)

        assert len(prompts) == 0

    async def test_add_pending_prompt_auto_creates_window(self) -> None:
        """Should auto-create a window if none exists."""
        backend = MockBackend()
        prompt = backend.add_pending_prompt(message="Auto window")
        assert prompt.window is not None
        assert prompt.window.title == "Kiro - Test Project"


class TestMockBackendClicks:
    """Tests for click recording in the mock backend."""

    async def test_click_records_interaction(self) -> None:
        """Should record click interactions."""
        backend = MockBackend()
        element = UIElement(
            id="btn_1",
            name="Allow",
            element_type=ElementType.BUTTON,
            text="Allow",
        )
        result = await backend.click_element(element)
        assert result is True
        assert len(backend.click_records) == 1
        assert backend.click_records[0].element.text == "Allow"
        assert backend.click_records[0].success is True

    async def test_click_failure_mode(self) -> None:
        """Should simulate click failures when configured."""
        backend = MockBackend()
        backend.set_click_failure(should_fail=True)
        element = UIElement(
            id="btn_1",
            name="Allow",
            element_type=ElementType.BUTTON,
            text="Allow",
        )
        result = await backend.click_element(element)
        assert result is False
        assert backend.click_records[0].success is False

    async def test_click_failure_with_max_count(self) -> None:
        """Should fail a limited number of times then succeed."""
        backend = MockBackend()
        backend.set_click_failure(should_fail=True, max_failures=2)
        element = UIElement(
            id="btn_1",
            name="Allow",
            element_type=ElementType.BUTTON,
            text="Allow",
        )

        # First two clicks fail
        result1 = await backend.click_element(element)
        result2 = await backend.click_element(element)
        # Third click succeeds
        result3 = await backend.click_element(element)

        assert result1 is False
        assert result2 is False
        assert result3 is True

    async def test_multiple_clicks_recorded(self) -> None:
        """Should record all click interactions."""
        backend = MockBackend()
        elements = [
            UIElement(id=f"btn_{i}", name=f"Button{i}", element_type=ElementType.BUTTON, text=f"Button{i}")
            for i in range(3)
        ]
        for elem in elements:
            await backend.click_element(elem)

        assert len(backend.click_records) == 3


class TestMockBackendScreenshot:
    """Tests for screenshot simulation."""

    async def test_take_screenshot_returns_data(self) -> None:
        """Should return simulated screenshot data."""
        backend = MockBackend()
        backend.add_window()
        window_info = WindowInfo(
            handle=1, title="Kiro", process_name="kiro.exe", is_active=True
        )
        data = await backend.take_screenshot(window_info)
        assert data == b"PNG_MOCK_SCREENSHOT_DATA"

    async def test_take_screenshot_custom_data(self) -> None:
        """Should return custom screenshot data when configured."""
        backend = MockBackend()
        backend.set_screenshot_data(b"CUSTOM_DATA")
        window_info = WindowInfo(
            handle=1, title="Kiro", process_name="kiro.exe", is_active=True
        )
        data = await backend.take_screenshot(window_info)
        assert data == b"CUSTOM_DATA"


class TestMockBackendScreenState:
    """Tests for screen state reporting."""

    async def test_get_screen_state_no_windows(self) -> None:
        """Should report no window found when none exist."""
        backend = MockBackend()
        state = await backend.get_screen_state()
        assert state["window_found"] is False

    async def test_get_screen_state_with_window(self) -> None:
        """Should report window info when window exists."""
        backend = MockBackend()
        window = backend.add_window(
            MockWindow(title="Kiro - Project", is_active=True)
        )
        window.elements = [
            UIElement(
                id="el_1",
                name="Button",
                element_type=ElementType.BUTTON,
                text="Click me",
                is_enabled=True,
            )
        ]
        state = await backend.get_screen_state()
        assert state["window_found"] is True
        assert state["window_title"] == "Kiro - Project"
        assert state["element_count"] == 1
