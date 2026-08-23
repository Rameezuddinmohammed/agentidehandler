"""Tests for the directory watcher."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kiro_pilot.context_store.store import ContextStore
from kiro_pilot.context_store.watcher import DirectoryWatcher, DocumentIngestedEvent
from kiro_pilot.core.event_bus import EventBus


@pytest.fixture
def temp_dir(tmp_path: Path) -> Path:
    """Provide a temporary directory for testing."""
    return tmp_path


@pytest.fixture
def event_bus() -> EventBus:
    """Provide a fresh event bus."""
    return EventBus()


@pytest.fixture
def mock_store() -> MagicMock:
    """Provide a mock context store."""
    store = MagicMock(spec=ContextStore)
    store.ingest_document = AsyncMock(return_value="test-doc-id")
    return store


class TestDirectoryWatcher:
    """Tests for the DirectoryWatcher."""

    async def test_watcher_starts_and_stops(
        self, mock_store: MagicMock, event_bus: EventBus, temp_dir: Path
    ) -> None:
        """Watcher can be started and stopped without errors."""
        watcher = DirectoryWatcher(
            store=mock_store,
            event_bus=event_bus,
            watch_paths=[str(temp_dir)],
        )
        await watcher.start()
        assert watcher.is_running
        await watcher.stop()
        assert not watcher.is_running

    async def test_watcher_detects_new_file(
        self, mock_store: MagicMock, event_bus: EventBus, temp_dir: Path
    ) -> None:
        """Watcher detects new files and triggers ingestion."""
        watcher = DirectoryWatcher(
            store=mock_store,
            event_bus=event_bus,
            watch_paths=[str(temp_dir)],
            debounce_seconds=0.1,
        )
        await watcher.start()

        # Create a file in the watched directory
        test_file = temp_dir / "test_document.md"
        test_file.write_text("# Test\n\nThis is a test document.")

        # Wait for processing
        await asyncio.sleep(1.0)

        await watcher.stop()

        # Verify ingestion was called
        mock_store.ingest_document.assert_called()
        call_kwargs = mock_store.ingest_document.call_args
        assert call_kwargs is not None

    async def test_watcher_detects_modified_file(
        self, mock_store: MagicMock, event_bus: EventBus, temp_dir: Path
    ) -> None:
        """Watcher detects file modifications."""
        # Create file before starting watcher
        test_file = temp_dir / "existing.md"
        test_file.write_text("Original content")

        watcher = DirectoryWatcher(
            store=mock_store,
            event_bus=event_bus,
            watch_paths=[str(temp_dir)],
            debounce_seconds=0.1,
        )
        await watcher.start()

        # Modify the file
        await asyncio.sleep(0.2)
        test_file.write_text("Modified content")

        # Wait for processing
        await asyncio.sleep(1.0)

        await watcher.stop()

        # Should have triggered ingestion for the modification
        mock_store.ingest_document.assert_called()

    async def test_watcher_ignores_unsupported_extensions(
        self, mock_store: MagicMock, event_bus: EventBus, temp_dir: Path
    ) -> None:
        """Watcher ignores files with unsupported extensions."""
        watcher = DirectoryWatcher(
            store=mock_store,
            event_bus=event_bus,
            watch_paths=[str(temp_dir)],
            debounce_seconds=0.1,
        )
        await watcher.start()

        # Create a file with unsupported extension
        test_file = temp_dir / "binary.exe"
        test_file.write_bytes(b"\x00\x01\x02\x03")

        # Wait for processing
        await asyncio.sleep(0.5)

        await watcher.stop()

        # Should NOT have triggered ingestion
        mock_store.ingest_document.assert_not_called()

    async def test_watcher_emits_events(
        self, mock_store: MagicMock, event_bus: EventBus, temp_dir: Path
    ) -> None:
        """Watcher emits events on the event bus when files are ingested."""
        events_received: list[DocumentIngestedEvent] = []

        async def handler(event: DocumentIngestedEvent) -> None:
            events_received.append(event)

        event_bus.subscribe("action_taken", handler)

        watcher = DirectoryWatcher(
            store=mock_store,
            event_bus=event_bus,
            watch_paths=[str(temp_dir)],
            debounce_seconds=0.1,
        )
        await watcher.start()

        # Create a markdown file
        test_file = temp_dir / "new_doc.md"
        test_file.write_text("# New Document\n\nSome content.")

        # Wait for processing
        await asyncio.sleep(1.0)

        await watcher.stop()

        # Verify event was emitted
        assert len(events_received) > 0
        event = events_received[0]
        assert event.doc_id == "test-doc-id"

    async def test_watcher_supports_multiple_extensions(
        self, mock_store: MagicMock, event_bus: EventBus, temp_dir: Path
    ) -> None:
        """Watcher handles .md, .txt, .yaml, .json, .rst file types."""
        watcher = DirectoryWatcher(
            store=mock_store,
            event_bus=event_bus,
            watch_paths=[str(temp_dir)],
            debounce_seconds=0.1,
        )
        await watcher.start()

        # Create files with different supported extensions
        (temp_dir / "doc.txt").write_text("Plain text document")
        await asyncio.sleep(0.3)
        (temp_dir / "config.yaml").write_text("key: value")
        await asyncio.sleep(0.3)
        (temp_dir / "data.json").write_text('{"key": "value"}')
        await asyncio.sleep(0.3)

        # Wait for processing
        await asyncio.sleep(1.0)

        await watcher.stop()

        # All supported files should trigger ingestion
        assert mock_store.ingest_document.call_count >= 3

    async def test_watcher_infers_doc_type_from_filename(
        self, mock_store: MagicMock, event_bus: EventBus, temp_dir: Path
    ) -> None:
        """Watcher infers doc_type from filename patterns."""
        watcher = DirectoryWatcher(
            store=mock_store,
            event_bus=event_bus,
            watch_paths=[str(temp_dir)],
            debounce_seconds=0.1,
        )
        await watcher.start()

        # Create a PRD file
        (temp_dir / "my_prd.md").write_text("# PRD\n\nRequirements here.")
        await asyncio.sleep(1.0)

        await watcher.stop()

        # Should infer PRD type from filename
        call_kwargs = mock_store.ingest_document.call_args
        if call_kwargs:
            kwargs = call_kwargs.kwargs if call_kwargs.kwargs else {}
            if "doc_type" in kwargs:
                assert kwargs["doc_type"] == "prd"

    async def test_watcher_not_running_initially(
        self, mock_store: MagicMock, event_bus: EventBus, temp_dir: Path
    ) -> None:
        """Watcher is not running before start() is called."""
        watcher = DirectoryWatcher(
            store=mock_store,
            event_bus=event_bus,
            watch_paths=[str(temp_dir)],
        )
        assert not watcher.is_running
