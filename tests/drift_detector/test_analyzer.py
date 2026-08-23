"""Tests for the DriftAnalyzer class."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kiro_pilot.config.settings import DriftConfig
from kiro_pilot.core.models import DocType, Document, DriftReport
from kiro_pilot.drift_detector.analyzer import DriftAnalyzer


@pytest.fixture
def mock_embedder() -> MagicMock:
    """Provide a mock embedder."""
    embedder = MagicMock()
    # Default: return a unit vector for any text
    embedder.embed_text.return_value = [1.0, 0.0, 0.0]
    embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]
    return embedder


@pytest.fixture
def mock_context_store() -> AsyncMock:
    """Provide a mock context store."""
    store = AsyncMock()
    store.query.return_value = [
        Document(
            id="plan-001",
            title="Implementation Plan",
            content="Build the authentication module with login and signup endpoints.",
            doc_type=DocType.PLAN,
            metadata={},
        )
    ]
    return store


@pytest.fixture
def drift_config() -> DriftConfig:
    """Provide a drift config with a known threshold."""
    return DriftConfig(
        check_interval_seconds=30,
        drift_threshold=0.3,  # Score > 30 triggers drift
        strictness_level="medium",
    )


@pytest.fixture
def analyzer(
    mock_context_store: AsyncMock,
    mock_embedder: MagicMock,
    drift_config: DriftConfig,
    tmp_path: Path,
) -> DriftAnalyzer:
    """Provide a DriftAnalyzer instance with mocks."""
    return DriftAnalyzer(
        context_store=mock_context_store,
        embedder=mock_embedder,
        config=drift_config,
        workspace_root=tmp_path,
    )


class TestCheckAlignment:
    """Tests for the check_alignment method."""

    async def test_aligned_action_returns_none(
        self, analyzer: DriftAnalyzer, mock_embedder: MagicMock
    ) -> None:
        """When action matches plan, should return None (aligned)."""
        # Both embeddings identical = cosine similarity 1.0 = drift 0
        mock_embedder.embed_text.return_value = [1.0, 0.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        result = await analyzer.check_alignment(
            "Implementing the authentication module"
        )
        # Drift score would be 0, which is <= threshold (30), so returns None
        assert result is None

    async def test_drifting_action_returns_report(
        self, analyzer: DriftAnalyzer, mock_embedder: MagicMock
    ) -> None:
        """When action contradicts plan, should return a DriftReport."""
        # Orthogonal vectors = cosine similarity 0 = drift 100
        mock_embedder.embed_text.return_value = [0.0, 1.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        result = await analyzer.check_alignment(
            "Setting up a completely unrelated gaming system"
        )
        assert result is not None
        assert isinstance(result, DriftReport)
        assert result.planned_vs_actual["drift_score"] == 100.0

    async def test_moderate_drift_returns_report(
        self, analyzer: DriftAnalyzer, mock_embedder: MagicMock
    ) -> None:
        """When action partially matches plan, drift score is moderate."""
        # 45-degree angle = cosine similarity ~0.707 = drift ~29.3
        import math

        val = math.sqrt(2) / 2
        mock_embedder.embed_text.return_value = [val, val, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        result = await analyzer.check_alignment("Working on login page styling")
        # Drift score ~29.3, threshold is 30, so should be None (just barely aligned)
        assert result is None

    async def test_report_contains_severity(
        self, analyzer: DriftAnalyzer, mock_embedder: MagicMock
    ) -> None:
        """DriftReport should have a severity field."""
        mock_embedder.embed_text.return_value = [0.0, 1.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        result = await analyzer.check_alignment("Unrelated task")
        assert result is not None
        assert result.severity == "off_track"

    async def test_report_has_recommendation(
        self, analyzer: DriftAnalyzer, mock_embedder: MagicMock
    ) -> None:
        """DriftReport should include a recommendation."""
        mock_embedder.embed_text.return_value = [0.0, 1.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        result = await analyzer.check_alignment("Unrelated task")
        assert result is not None
        assert result.recommendation != ""

    async def test_no_context_returns_moderate_drift(
        self,
        mock_context_store: AsyncMock,
        mock_embedder: MagicMock,
        drift_config: DriftConfig,
        tmp_path: Path,
    ) -> None:
        """When no plan context is found, should return moderate drift."""
        mock_context_store.query.return_value = []
        analyzer = DriftAnalyzer(
            context_store=mock_context_store,
            embedder=mock_embedder,
            config=drift_config,
            workspace_root=tmp_path,
        )

        result = await analyzer.check_alignment("Some action")
        # No context -> strategy returns 50 -> exceeds threshold 30
        assert result is not None
        assert result.planned_vs_actual["drift_score"] == 50.0


class TestGetCurrentState:
    """Tests for get_current_state method."""

    async def test_returns_workspace_root(
        self, analyzer: DriftAnalyzer, tmp_path: Path
    ) -> None:
        """Should return workspace root in state."""
        state = await analyzer.get_current_state()
        assert state["workspace_root"] == str(tmp_path)

    async def test_returns_file_tree(
        self, analyzer: DriftAnalyzer, tmp_path: Path
    ) -> None:
        """Should list files in workspace."""
        # Create some files in the temp directory
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "main.py").write_text("print('hello')")
        (tmp_path / "README.md").write_text("# Project")

        state = await analyzer.get_current_state()
        assert "README.md" in state["file_tree"]
        assert "src/main.py" in state["file_tree"]

    async def test_excludes_hidden_directories(
        self, analyzer: DriftAnalyzer, tmp_path: Path
    ) -> None:
        """Should exclude hidden directories like .git."""
        (tmp_path / ".git").mkdir()
        (tmp_path / ".git" / "config").write_text("git config")
        (tmp_path / "visible.py").write_text("code")

        state = await analyzer.get_current_state()
        assert "visible.py" in state["file_tree"]
        assert ".git/config" not in state["file_tree"]

    async def test_returns_recent_commits(
        self, analyzer: DriftAnalyzer
    ) -> None:
        """Should return git log entries (may be empty if not in a git repo)."""
        state = await analyzer.get_current_state()
        # tmp_path is not a git repo so this should be empty
        assert isinstance(state["recent_commits"], list)


class TestCompareToPlan:
    """Tests for compare_to_plan method."""

    async def test_no_plan_docs_returns_single_report(
        self,
        mock_context_store: AsyncMock,
        mock_embedder: MagicMock,
        drift_config: DriftConfig,
        tmp_path: Path,
    ) -> None:
        """When no plan documents exist, should return a single advisory report."""
        mock_context_store.query.return_value = []
        analyzer = DriftAnalyzer(
            context_store=mock_context_store,
            embedder=mock_embedder,
            config=drift_config,
            workspace_root=tmp_path,
        )

        reports = await analyzer.compare_to_plan()
        assert len(reports) == 1
        assert "No plan documents found" in reports[0].description

    async def test_returns_report_per_plan_doc(
        self, analyzer: DriftAnalyzer, mock_context_store: AsyncMock
    ) -> None:
        """Should return one report per plan document found."""
        mock_context_store.query.return_value = [
            Document(
                id="p1",
                title="Plan 1",
                content="Phase 1: Build core",
                doc_type=DocType.PLAN,
            ),
            Document(
                id="p2",
                title="Plan 2",
                content="Phase 2: Build UI",
                doc_type=DocType.PLAN,
            ),
        ]

        reports = await analyzer.compare_to_plan()
        assert len(reports) == 2

    async def test_compare_with_specific_plan(
        self, analyzer: DriftAnalyzer, mock_embedder: MagicMock
    ) -> None:
        """Should accept a specific plan document to compare against."""
        mock_embedder.embed_text.return_value = [1.0, 0.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        plan = Document(
            id="specific-plan",
            title="My Plan",
            content="Implement drift detection module",
            doc_type=DocType.PLAN,
        )

        reports = await analyzer.compare_to_plan(plan)
        assert len(reports) == 1
        assert "My Plan" in reports[0].description
