"""Progress tracker for monitoring development state.

Maintains a running summary of what has been accomplished, tracks files
created/modified, features implemented, and milestones completed.
Stores state in a JSON file for persistence across restarts.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from kiro_pilot.context_store.store import ContextStore
from kiro_pilot.core.models import DocType


class FileChange(BaseModel):
    """Record of a file change."""

    path: str
    change_type: str  # "created", "modified", "deleted"
    timestamp: float = Field(default_factory=time.time)
    description: str = ""


class FeatureRecord(BaseModel):
    """Record of a feature that has been implemented."""

    name: str
    description: str = ""
    timestamp: float = Field(default_factory=time.time)
    related_files: list[str] = Field(default_factory=list)


class MilestoneRecord(BaseModel):
    """Record of a milestone and its completion status."""

    name: str
    description: str = ""
    keywords: list[str] = Field(default_factory=list)
    order: int = 0
    completed: bool = False
    completed_at: float | None = None


class ProgressState(BaseModel):
    """Complete progress state, serialized to JSON."""

    file_changes: list[FileChange] = Field(default_factory=list)
    features: list[FeatureRecord] = Field(default_factory=list)
    milestones: list[MilestoneRecord] = Field(default_factory=list)
    last_updated: float = Field(default_factory=time.time)


class ProgressTracker:
    """Tracks development progress and compares against plan milestones.

    Maintains state across restarts via JSON persistence.
    """

    def __init__(
        self,
        state_file: str | Path,
        context_store: ContextStore | None = None,
    ) -> None:
        """Initialize the progress tracker.

        Args:
            state_file: Path to JSON file for persisting state.
            context_store: Optional context store for querying plan documents.
        """
        self._state_file = Path(state_file)
        self._context_store = context_store
        self._state = self._load_state()

    @property
    def state(self) -> ProgressState:
        """Return the current progress state."""
        return self._state

    def _load_state(self) -> ProgressState:
        """Load state from JSON file, or create new state if file doesn't exist."""
        if self._state_file.exists():
            try:
                data = json.loads(self._state_file.read_text(encoding="utf-8"))
                return ProgressState(**data)
            except (json.JSONDecodeError, ValueError):
                return ProgressState()
        return ProgressState()

    def _save_state(self) -> None:
        """Persist current state to JSON file."""
        self._state.last_updated = time.time()
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        self._state_file.write_text(
            self._state.model_dump_json(indent=2),
            encoding="utf-8",
        )

    def record_file_change(
        self,
        path: str,
        change_type: str,
        description: str = "",
    ) -> None:
        """Record a file change.

        Args:
            path: Path of the file that changed.
            change_type: Type of change ("created", "modified", "deleted").
            description: Optional description of the change.
        """
        change = FileChange(
            path=path,
            change_type=change_type,
            description=description,
        )
        self._state.file_changes.append(change)
        self._save_state()

    def record_feature(
        self,
        name: str,
        description: str = "",
        related_files: list[str] | None = None,
    ) -> None:
        """Record a feature that has been implemented.

        Args:
            name: Name of the feature.
            description: Description of what was implemented.
            related_files: List of file paths related to this feature.
        """
        feature = FeatureRecord(
            name=name,
            description=description,
            related_files=related_files or [],
        )
        self._state.features.append(feature)
        self._save_state()

    def set_milestones(self, milestones: list[dict[str, Any]]) -> None:
        """Set the plan milestones to track against.

        Args:
            milestones: List of milestone dicts with keys:
                - name: milestone name
                - description: milestone description
                - keywords: keywords to match actions against
                - order: expected order (1-based)
        """
        self._state.milestones = [
            MilestoneRecord(
                name=m.get("name", ""),
                description=m.get("description", ""),
                keywords=m.get("keywords", []),
                order=m.get("order", 0),
                completed=m.get("completed", False),
                completed_at=m.get("completed_at"),
            )
            for m in milestones
        ]
        self._save_state()

    def mark_milestone_completed(self, milestone_name: str) -> bool:
        """Mark a milestone as completed.

        Args:
            milestone_name: Name of the milestone to mark as completed.

        Returns:
            True if the milestone was found and marked, False otherwise.
        """
        for milestone in self._state.milestones:
            if milestone.name == milestone_name:
                milestone.completed = True
                milestone.completed_at = time.time()
                self._save_state()
                return True
        return False

    def get_completed_milestones(self) -> list[MilestoneRecord]:
        """Return list of completed milestones."""
        return [m for m in self._state.milestones if m.completed]

    def get_pending_milestones(self) -> list[MilestoneRecord]:
        """Return list of pending (incomplete) milestones."""
        return [m for m in self._state.milestones if not m.completed]

    def get_completion_percentage(self) -> float:
        """Calculate overall milestone completion percentage.

        Returns:
            Percentage of milestones completed (0-100).
        """
        if not self._state.milestones:
            return 0.0
        completed = sum(1 for m in self._state.milestones if m.completed)
        return (completed / len(self._state.milestones)) * 100.0

    def get_recent_changes(self, limit: int = 10) -> list[FileChange]:
        """Get the most recent file changes.

        Args:
            limit: Maximum number of changes to return.

        Returns:
            List of recent file changes, most recent first.
        """
        sorted_changes = sorted(
            self._state.file_changes,
            key=lambda c: c.timestamp,
            reverse=True,
        )
        return sorted_changes[:limit]

    async def extract_milestones_from_plan(self) -> list[MilestoneRecord]:
        """Extract milestones from ingested plan documents via context store.

        Queries the context store for plan/PRD documents and extracts
        milestone information from them.

        Returns:
            List of extracted milestones.
        """
        if self._context_store is None:
            return []

        # Query for plan and PRD documents
        plan_docs = await self._context_store.query(
            "project milestones phases implementation plan",
            top_k=10,
        )

        milestones: list[MilestoneRecord] = []
        order = 1

        for doc in plan_docs:
            if doc.doc_type in (DocType.PLAN, DocType.PRD):
                # Extract milestone-like content from the document
                extracted = self._parse_milestones_from_content(
                    doc.content, start_order=order
                )
                milestones.extend(extracted)
                order += len(extracted)

        if milestones:
            self._state.milestones = milestones
            self._save_state()

        return milestones

    def _parse_milestones_from_content(
        self, content: str, start_order: int = 1
    ) -> list[MilestoneRecord]:
        """Parse milestone information from document content.

        Looks for common patterns indicating milestones:
        - "Phase N: ..."
        - "Milestone N: ..."
        - Numbered lists with feature descriptions

        Args:
            content: Document content to parse.
            start_order: Starting order number for extracted milestones.

        Returns:
            List of extracted milestone records.
        """
        import re

        milestones: list[MilestoneRecord] = []
        order = start_order

        # Pattern: "Phase N: description" or "Milestone N: description"
        phase_pattern = re.compile(
            r"(?:Phase|Milestone|Step)\s+(\d+)\s*[:.-]\s*(.+?)(?:\n|$)",
            re.IGNORECASE,
        )

        for match in phase_pattern.finditer(content):
            description = match.group(2).strip()
            # Generate keywords from the description
            keywords = [
                word.lower()
                for word in description.split()
                if len(word) > 3
            ]
            milestones.append(
                MilestoneRecord(
                    name=f"Phase {match.group(1)}: {description}",
                    description=description,
                    keywords=keywords[:5],  # Limit keywords
                    order=order,
                )
            )
            order += 1

        return milestones

    def get_summary(self) -> dict[str, Any]:
        """Get a summary of the current progress.

        Returns:
            Dict with summary information including counts and percentages.
        """
        return {
            "total_file_changes": len(self._state.file_changes),
            "features_implemented": len(self._state.features),
            "milestones_total": len(self._state.milestones),
            "milestones_completed": len(self.get_completed_milestones()),
            "milestones_pending": len(self.get_pending_milestones()),
            "completion_percentage": self.get_completion_percentage(),
            "last_updated": self._state.last_updated,
        }
