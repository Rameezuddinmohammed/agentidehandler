"""Tests for the ProgressTracker class."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from kiro_pilot.core.models import DocType, Document
from kiro_pilot.drift_detector.tracker import (
    FileChange,
    MilestoneRecord,
    ProgressState,
    ProgressTracker,
)


@pytest.fixture
def state_file(tmp_path: Path) -> Path:
    """Provide a temporary state file path."""
    return tmp_path / "progress_state.json"


@pytest.fixture
def tracker(state_file: Path) -> ProgressTracker:
    """Provide a ProgressTracker instance."""
    return ProgressTracker(state_file=state_file)


class TestFileChangeTracking:
    """Tests for file change recording."""

    def test_record_file_change(self, tracker: ProgressTracker) -> None:
        """Should record a file change."""
        tracker.record_file_change("src/main.py", "created", "Initial file")
        assert len(tracker.state.file_changes) == 1
        assert tracker.state.file_changes[0].path == "src/main.py"
        assert tracker.state.file_changes[0].change_type == "created"

    def test_multiple_file_changes(self, tracker: ProgressTracker) -> None:
        """Should accumulate multiple file changes."""
        tracker.record_file_change("src/a.py", "created")
        tracker.record_file_change("src/b.py", "created")
        tracker.record_file_change("src/a.py", "modified")
        assert len(tracker.state.file_changes) == 3

    def test_get_recent_changes(self, tracker: ProgressTracker) -> None:
        """Should return most recent changes first."""
        tracker.record_file_change("first.py", "created")
        tracker.record_file_change("second.py", "created")
        tracker.record_file_change("third.py", "created")

        recent = tracker.get_recent_changes(limit=2)
        assert len(recent) == 2
        assert recent[0].path == "third.py"


class TestFeatureTracking:
    """Tests for feature recording."""

    def test_record_feature(self, tracker: ProgressTracker) -> None:
        """Should record a feature."""
        tracker.record_feature(
            "auth-module",
            "Authentication module implementation",
            ["src/auth.py", "tests/test_auth.py"],
        )
        assert len(tracker.state.features) == 1
        assert tracker.state.features[0].name == "auth-module"
        assert len(tracker.state.features[0].related_files) == 2

    def test_multiple_features(self, tracker: ProgressTracker) -> None:
        """Should accumulate features."""
        tracker.record_feature("feat-1", "First feature")
        tracker.record_feature("feat-2", "Second feature")
        assert len(tracker.state.features) == 2


class TestMilestoneTracking:
    """Tests for milestone management."""

    def test_set_milestones(self, tracker: ProgressTracker) -> None:
        """Should set milestones from a list."""
        milestones = [
            {"name": "Core", "description": "Core system", "keywords": ["core"], "order": 1},
            {"name": "UI", "description": "User interface", "keywords": ["ui"], "order": 2},
        ]
        tracker.set_milestones(milestones)
        assert len(tracker.state.milestones) == 2
        assert tracker.state.milestones[0].name == "Core"
        assert tracker.state.milestones[1].order == 2

    def test_mark_milestone_completed(self, tracker: ProgressTracker) -> None:
        """Should mark a milestone as completed."""
        tracker.set_milestones([
            {"name": "Core", "keywords": ["core"], "order": 1},
        ])
        result = tracker.mark_milestone_completed("Core")
        assert result is True
        assert tracker.state.milestones[0].completed is True
        assert tracker.state.milestones[0].completed_at is not None

    def test_mark_nonexistent_milestone(self, tracker: ProgressTracker) -> None:
        """Should return False for nonexistent milestone."""
        tracker.set_milestones([
            {"name": "Core", "keywords": ["core"], "order": 1},
        ])
        result = tracker.mark_milestone_completed("NonExistent")
        assert result is False

    def test_get_completed_milestones(self, tracker: ProgressTracker) -> None:
        """Should return only completed milestones."""
        tracker.set_milestones([
            {"name": "A", "keywords": [], "order": 1},
            {"name": "B", "keywords": [], "order": 2},
            {"name": "C", "keywords": [], "order": 3},
        ])
        tracker.mark_milestone_completed("A")
        tracker.mark_milestone_completed("C")

        completed = tracker.get_completed_milestones()
        assert len(completed) == 2
        assert completed[0].name == "A"
        assert completed[1].name == "C"

    def test_get_pending_milestones(self, tracker: ProgressTracker) -> None:
        """Should return only pending milestones."""
        tracker.set_milestones([
            {"name": "A", "keywords": [], "order": 1},
            {"name": "B", "keywords": [], "order": 2},
        ])
        tracker.mark_milestone_completed("A")

        pending = tracker.get_pending_milestones()
        assert len(pending) == 1
        assert pending[0].name == "B"

    def test_get_completion_percentage(self, tracker: ProgressTracker) -> None:
        """Should calculate correct completion percentage."""
        tracker.set_milestones([
            {"name": "A", "keywords": [], "order": 1},
            {"name": "B", "keywords": [], "order": 2},
            {"name": "C", "keywords": [], "order": 3},
            {"name": "D", "keywords": [], "order": 4},
        ])
        tracker.mark_milestone_completed("A")
        tracker.mark_milestone_completed("B")

        assert tracker.get_completion_percentage() == 50.0

    def test_completion_percentage_no_milestones(self, tracker: ProgressTracker) -> None:
        """Should return 0 when no milestones are set."""
        assert tracker.get_completion_percentage() == 0.0


class TestPersistence:
    """Tests for JSON persistence."""

    def test_saves_state_to_file(
        self, tracker: ProgressTracker, state_file: Path
    ) -> None:
        """Should persist state to JSON file."""
        tracker.record_file_change("test.py", "created")
        assert state_file.exists()

        data = json.loads(state_file.read_text())
        assert len(data["file_changes"]) == 1

    def test_loads_state_from_file(self, state_file: Path) -> None:
        """Should load state from existing JSON file."""
        # Write some state
        state = ProgressState(
            file_changes=[
                FileChange(path="existing.py", change_type="modified")
            ],
            milestones=[
                MilestoneRecord(name="M1", order=1, completed=True)
            ],
        )
        state_file.write_text(state.model_dump_json(indent=2))

        # Create new tracker pointing to same file
        tracker = ProgressTracker(state_file=state_file)
        assert len(tracker.state.file_changes) == 1
        assert tracker.state.file_changes[0].path == "existing.py"
        assert len(tracker.state.milestones) == 1
        assert tracker.state.milestones[0].completed is True

    def test_handles_corrupt_state_file(self, state_file: Path) -> None:
        """Should handle corrupt JSON gracefully."""
        state_file.write_text("not valid json {{{")
        tracker = ProgressTracker(state_file=state_file)
        # Should initialize with empty state
        assert len(tracker.state.file_changes) == 0

    def test_creates_parent_directories(self, tmp_path: Path) -> None:
        """Should create parent directories if they don't exist."""
        nested_file = tmp_path / "deep" / "nested" / "state.json"
        tracker = ProgressTracker(state_file=nested_file)
        tracker.record_file_change("test.py", "created")
        assert nested_file.exists()


class TestMilestoneExtraction:
    """Tests for extracting milestones from plan documents."""

    async def test_extract_milestones_from_plan(self, state_file: Path) -> None:
        """Should extract milestones from plan documents."""
        mock_store = AsyncMock()
        mock_store.query.return_value = [
            Document(
                id="plan-1",
                title="Project Plan",
                content=(
                    "Phase 1: Core infrastructure setup\n"
                    "Phase 2: UI automation layer\n"
                    "Phase 3: Dashboard implementation"
                ),
                doc_type=DocType.PLAN,
            )
        ]

        tracker = ProgressTracker(state_file=state_file, context_store=mock_store)
        milestones = await tracker.extract_milestones_from_plan()

        assert len(milestones) == 3
        assert "Core" in milestones[0].name
        assert milestones[0].order == 1
        assert milestones[2].order == 3

    async def test_extract_milestones_no_store(self, state_file: Path) -> None:
        """Should return empty list when no context store is available."""
        tracker = ProgressTracker(state_file=state_file)
        milestones = await tracker.extract_milestones_from_plan()
        assert milestones == []


class TestSummary:
    """Tests for progress summary."""

    def test_get_summary(self, tracker: ProgressTracker) -> None:
        """Should return a complete summary dict."""
        tracker.record_file_change("a.py", "created")
        tracker.record_feature("feat-1", "Feature one")
        tracker.set_milestones([
            {"name": "M1", "keywords": [], "order": 1},
            {"name": "M2", "keywords": [], "order": 2},
        ])
        tracker.mark_milestone_completed("M1")

        summary = tracker.get_summary()
        assert summary["total_file_changes"] == 1
        assert summary["features_implemented"] == 1
        assert summary["milestones_total"] == 2
        assert summary["milestones_completed"] == 1
        assert summary["milestones_pending"] == 1
        assert summary["completion_percentage"] == 50.0
