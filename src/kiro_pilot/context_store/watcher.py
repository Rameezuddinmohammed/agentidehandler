"""File system watcher for automatic document re-ingestion.

Uses watchdog to monitor configured directories for file changes.
On new/modified files, automatically re-ingests them into the context store.
Supports .md, .txt, .yaml, .json, .rst file types.
Emits events on the event bus when documents are ingested or updated.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from kiro_pilot.context_store.store import SUPPORTED_EXTENSIONS, ContextStore
from kiro_pilot.core.event_bus import BaseEvent, EventBus, EventType


@dataclass
class DocumentIngestedEvent(BaseEvent):
    """Event fired when a document is ingested or updated."""

    file_path: str = ""
    doc_id: str = ""
    action: str = "ingested"  # "ingested" or "updated"

    def __post_init__(self) -> None:
        self.event_type = EventType.ACTION_TAKEN


class _FileChangeHandler(FileSystemEventHandler):
    """Watchdog handler that queues file changes for async processing."""

    def __init__(self, change_queue: asyncio.Queue[tuple[str, str]]) -> None:
        super().__init__()
        self._queue = change_queue
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Set the event loop for thread-safe queue access."""
        self._loop = loop

    def _enqueue(self, event_type: str, path: str) -> None:
        """Thread-safe enqueue of a file change event."""
        file_path = Path(path)
        if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return
        if file_path.is_dir():
            return

        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._queue.put_nowait, (event_type, path))

    def on_created(self, event: FileSystemEvent) -> None:
        """Handle file creation."""
        if not event.is_directory:
            self._enqueue("created", str(event.src_path))

    def on_modified(self, event: FileSystemEvent) -> None:
        """Handle file modification."""
        if not event.is_directory:
            self._enqueue("modified", str(event.src_path))


class DirectoryWatcher:
    """Watches directories for file changes and triggers re-ingestion.

    Monitors configured directories using watchdog. When files with supported
    extensions are created or modified, they are automatically ingested into
    the context store. Events are emitted on the event bus for each ingestion.
    """

    def __init__(
        self,
        store: ContextStore,
        event_bus: EventBus,
        watch_paths: list[str | Path] | None = None,
        debounce_seconds: float = 1.0,
    ) -> None:
        """Initialize the directory watcher.

        Args:
            store: The context store to ingest documents into.
            event_bus: Event bus for publishing ingestion events.
            watch_paths: List of directory paths to watch.
            debounce_seconds: Debounce period to avoid duplicate processing.
        """
        self._store = store
        self._event_bus = event_bus
        self._watch_paths = [Path(p) for p in (watch_paths or [])]
        self._debounce_seconds = debounce_seconds
        self._observer: Observer | None = None
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._change_queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        self._last_processed: dict[str, float] = {}

    @property
    def is_running(self) -> bool:
        """Whether the watcher is currently running."""
        return self._running

    async def start(self) -> None:
        """Start watching the configured directories."""
        if self._running:
            return

        self._running = True
        loop = asyncio.get_event_loop()

        handler = _FileChangeHandler(self._change_queue)
        handler.set_loop(loop)

        self._observer = Observer()
        for path in self._watch_paths:
            if path.exists() and path.is_dir():
                self._observer.schedule(handler, str(path), recursive=True)

        self._observer.start()
        self._task = asyncio.create_task(self._process_changes())

    async def stop(self) -> None:
        """Stop watching directories."""
        self._running = False
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=5)
            self._observer = None

        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _process_changes(self) -> None:
        """Process queued file changes with debouncing."""
        while self._running:
            try:
                event_type, file_path = await asyncio.wait_for(
                    self._change_queue.get(), timeout=0.5
                )

                # Debounce: skip if we processed this file very recently
                now = time.time()
                last = self._last_processed.get(file_path, 0)
                if now - last < self._debounce_seconds:
                    continue

                self._last_processed[file_path] = now

                doc_type = self._infer_doc_type(file_path)

                # Ingest the file
                try:
                    doc_id = await self._store.ingest_document(
                        path=file_path,
                        doc_type=doc_type,
                        metadata={"source_path": file_path, "watch_event": event_type},
                    )

                    # Emit event
                    action = "updated" if event_type == "modified" else "ingested"
                    event = DocumentIngestedEvent(
                        file_path=file_path,
                        doc_id=doc_id,
                        action=action,
                    )
                    await self._event_bus.publish_and_process(event)
                except Exception:
                    # Log error in production; skip for now
                    pass

            except TimeoutError:
                continue
            except asyncio.CancelledError:
                break

    def _infer_doc_type(self, file_path: str) -> str:
        """Infer document type from filename."""
        from kiro_pilot.core.models import DocType

        name = Path(file_path).stem.lower()
        if "prd" in name or "requirement" in name:
            return DocType.PRD
        elif "plan" in name:
            return DocType.PLAN
        elif "arch" in name:
            return DocType.ARCHITECTURE
        elif "idea" in name:
            return DocType.IDEA
        else:
            return DocType.SPEC

    def add_watch_path(self, path: str | Path) -> None:
        """Add a new path to watch (can be called before or after start)."""
        watch_path = Path(path)
        self._watch_paths.append(watch_path)

        # If already running, schedule the new path
        if self._observer is not None and watch_path.exists() and watch_path.is_dir():
            handler = _FileChangeHandler(self._change_queue)
            try:
                loop = asyncio.get_event_loop()
                handler.set_loop(loop)
            except RuntimeError:
                pass
            self._observer.schedule(handler, str(watch_path), recursive=True)
