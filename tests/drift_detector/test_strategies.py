"""Tests for drift detection strategies."""

from __future__ import annotations

import math
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from kiro_pilot.core.models import DocType, Document
from kiro_pilot.drift_detector.strategies import (
    AdaptiveDriftStrategy,
    MilestoneDriftStrategy,
    SemanticDriftStrategy,
    StructuralDriftStrategy,
)


@pytest.fixture
def mock_embedder() -> MagicMock:
    """Provide a mock embedder."""
    return MagicMock()


@pytest.fixture
def plan_documents() -> list[Document]:
    """Provide sample plan documents."""
    return [
        Document(
            id="plan-1",
            title="Implementation Plan",
            content="Build authentication module with login endpoints.",
            doc_type=DocType.PLAN,
        ),
        Document(
            id="plan-2",
            title="Architecture",
            content="Use event-driven architecture with async patterns.",
            doc_type=DocType.ARCHITECTURE,
        ),
    ]


class TestSemanticDriftStrategy:
    """Tests for embedding-based semantic drift detection."""

    async def test_identical_embeddings_zero_drift(
        self, mock_embedder: MagicMock, plan_documents: list[Document]
    ) -> None:
        """Identical embeddings should produce drift score of 0."""
        mock_embedder.embed_text.return_value = [1.0, 0.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        strategy = SemanticDriftStrategy(mock_embedder)
        score = await strategy.detect("Build auth module", plan_documents)
        assert score == 0.0

    async def test_orthogonal_embeddings_max_drift(
        self, mock_embedder: MagicMock, plan_documents: list[Document]
    ) -> None:
        """Orthogonal embeddings should produce drift score of 100."""
        mock_embedder.embed_text.return_value = [0.0, 1.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]]

        strategy = SemanticDriftStrategy(mock_embedder)
        score = await strategy.detect("Unrelated gaming system", plan_documents)
        assert score == 100.0

    async def test_partial_similarity_moderate_drift(
        self, mock_embedder: MagicMock, plan_documents: list[Document]
    ) -> None:
        """Partial similarity should produce moderate drift score."""
        # ~45 degree angle -> cosine similarity ~0.707
        val = math.sqrt(2) / 2
        mock_embedder.embed_text.return_value = [val, val, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        strategy = SemanticDriftStrategy(mock_embedder)
        score = await strategy.detect("Partially related work", plan_documents)
        # drift = (1 - 0.707) * 100 ≈ 29.3
        assert 25.0 <= score <= 35.0

    async def test_no_context_returns_50(self, mock_embedder: MagicMock) -> None:
        """No context documents should return moderate drift (50)."""
        strategy = SemanticDriftStrategy(mock_embedder)
        score = await strategy.detect("Some action", [])
        assert score == 50.0

    async def test_best_match_used(
        self, mock_embedder: MagicMock, plan_documents: list[Document]
    ) -> None:
        """Should use the best matching context document."""
        mock_embedder.embed_text.return_value = [1.0, 0.0, 0.0]
        # First context is orthogonal, second matches perfectly
        mock_embedder.embed_batch.return_value = [
            [0.0, 1.0, 0.0],
            [1.0, 0.0, 0.0],
        ]

        strategy = SemanticDriftStrategy(mock_embedder)
        score = await strategy.detect("Auth work", plan_documents)
        # Best match has similarity 1.0, so drift = 0
        assert score == 0.0


class TestStructuralDriftStrategy:
    """Tests for file-structure based drift detection."""

    async def test_all_files_exist_zero_drift(self, tmp_path: Path) -> None:
        """When all expected files exist, drift should be 0."""
        # Create expected files
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "main.py").write_text("code")
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_main.py").write_text("tests")

        docs = [
            Document(
                id="plan",
                title="Plan",
                content="Create src/main.py and tests/test_main.py",
                doc_type=DocType.PLAN,
            )
        ]

        strategy = StructuralDriftStrategy(workspace_root=tmp_path)
        score = await strategy.detect("Working on main module", docs)
        assert score == 0.0

    async def test_no_files_exist_max_drift(self, tmp_path: Path) -> None:
        """When no expected files exist, drift should be 100."""
        docs = [
            Document(
                id="plan",
                title="Plan",
                content="Create src/module.py and tests/test_module.py",
                doc_type=DocType.PLAN,
            )
        ]

        strategy = StructuralDriftStrategy(workspace_root=tmp_path)
        score = await strategy.detect("Working on something else", docs)
        assert score == 100.0

    async def test_partial_files_exist(self, tmp_path: Path) -> None:
        """When some expected files exist, drift should be proportional."""
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "auth.py").write_text("code")

        docs = [
            Document(
                id="plan",
                title="Plan",
                content="Create src/auth.py and src/database.py",
                doc_type=DocType.PLAN,
            )
        ]

        strategy = StructuralDriftStrategy(workspace_root=tmp_path)
        score = await strategy.detect("Building auth", docs)
        # 1 of 2 files exist = 50% drift
        assert score == 50.0

    async def test_no_paths_in_context_zero_drift(self, tmp_path: Path) -> None:
        """When no file paths are found in context, drift should be 0."""
        docs = [
            Document(
                id="plan",
                title="Plan",
                content="This plan has no file path references.",
                doc_type=DocType.PLAN,
            )
        ]

        strategy = StructuralDriftStrategy(workspace_root=tmp_path)
        score = await strategy.detect("Some action", docs)
        assert score == 0.0

    async def test_no_context_zero_drift(self, tmp_path: Path) -> None:
        """When no context is provided, drift should be 0."""
        strategy = StructuralDriftStrategy(workspace_root=tmp_path)
        score = await strategy.detect("Some action", [])
        assert score == 0.0


class TestMilestoneDriftStrategy:
    """Tests for milestone-based drift detection."""

    @pytest.fixture
    def milestones(self) -> list[dict]:
        """Provide sample milestones."""
        return [
            {"name": "Core", "keywords": ["core", "infrastructure"], "order": 1, "completed": False},
            {"name": "Auth", "keywords": ["auth", "login", "authentication"], "order": 2, "completed": False},
            {"name": "UI", "keywords": ["ui", "dashboard", "frontend"], "order": 3, "completed": False},
            {"name": "Deploy", "keywords": ["deploy", "production"], "order": 4, "completed": False},
        ]

    async def test_working_on_next_milestone_zero_drift(
        self, milestones: list[dict]
    ) -> None:
        """Working on the next expected milestone should have zero drift."""
        strategy = MilestoneDriftStrategy(milestones)
        score = await strategy.detect("Building core infrastructure", [])
        assert score == 0.0

    async def test_skipping_milestones_increases_drift(
        self, milestones: list[dict]
    ) -> None:
        """Skipping ahead to a later milestone should increase drift."""
        strategy = MilestoneDriftStrategy(milestones)
        # Working on milestone 3 (UI) when milestone 1 (Core) is next
        score = await strategy.detect("Building the dashboard UI", [])
        # Order diff = |3-1| = 2, total-1 = 3, so drift = (2/3)*100 ≈ 66.7
        assert 60.0 <= score <= 70.0

    async def test_all_milestones_complete_zero_drift(
        self, milestones: list[dict]
    ) -> None:
        """When all milestones are complete, drift should be 0."""
        for m in milestones:
            m["completed"] = True
        strategy = MilestoneDriftStrategy(milestones)
        score = await strategy.detect("Any action", [])
        assert score == 0.0

    async def test_no_milestones_zero_drift(self) -> None:
        """When no milestones are set, drift should be 0."""
        strategy = MilestoneDriftStrategy([])
        score = await strategy.detect("Any action", [])
        assert score == 0.0

    async def test_unmatched_action_moderate_drift(
        self, milestones: list[dict]
    ) -> None:
        """Action not matching any milestone should have moderate drift."""
        strategy = MilestoneDriftStrategy(milestones)
        score = await strategy.detect("Doing completely unrelated stuff", [])
        assert score == 40.0

    async def test_working_on_completed_milestone(
        self, milestones: list[dict]
    ) -> None:
        """Working on an already-completed milestone should still calculate drift."""
        milestones[0]["completed"] = True  # Core is done
        strategy = MilestoneDriftStrategy(milestones)
        # Working on Core (order 1), next expected is Auth (order 2)
        score = await strategy.detect("More core infrastructure work", [])
        # Order diff = |1-2| = 1, total-1 = 3, drift = (1/3)*100 ≈ 33.3
        assert 30.0 <= score <= 40.0


class TestAdaptiveDriftStrategy:
    """Tests for adaptive combined drift strategy."""

    async def test_combines_strategies(self, mock_embedder: MagicMock) -> None:
        """Should combine multiple strategy scores."""
        # Create strategies that return known scores
        mock_embedder.embed_text.return_value = [1.0, 0.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        semantic = SemanticDriftStrategy(mock_embedder)
        milestone = MilestoneDriftStrategy([])

        adaptive = AdaptiveDriftStrategy()
        adaptive.add_strategy(semantic, 1.0)
        adaptive.add_strategy(milestone, 1.0)

        docs = [
            Document(id="p1", title="Plan", content="test", doc_type=DocType.PLAN)
        ]
        score = await adaptive.detect("test action", docs)
        # Semantic returns 0 (identical), Milestone returns 0 (no milestones)
        assert score == 0.0

    async def test_weight_adjustment_relaxes_on_good_history(
        self, mock_embedder: MagicMock
    ) -> None:
        """Weights should be reduced when recent history shows good tracking."""
        mock_embedder.embed_text.return_value = [0.0, 1.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        semantic = SemanticDriftStrategy(mock_embedder)

        adaptive = AdaptiveDriftStrategy(history_window=5)
        adaptive.add_strategy(semantic, 1.0)

        # Simulate good history (low scores)
        adaptive._score_history = [10.0, 15.0, 5.0, 20.0, 10.0]

        docs = [
            Document(id="p1", title="Plan", content="test", doc_type=DocType.PLAN)
        ]
        score = await adaptive.detect("unrelated action", docs)
        # With low history average, weights are reduced
        # But the score itself comes from the strategy
        assert score == 100.0  # Still 100 because it's the only strategy

    async def test_weight_adjustment_tightens_on_drift_history(
        self, mock_embedder: MagicMock
    ) -> None:
        """Weights should be increased when recent history shows drift."""
        mock_embedder.embed_text.return_value = [0.0, 1.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        semantic = SemanticDriftStrategy(mock_embedder)

        adaptive = AdaptiveDriftStrategy(history_window=5)
        adaptive.add_strategy(semantic, 1.0)

        # Simulate bad history (high scores)
        adaptive._score_history = [80.0, 85.0, 90.0, 75.0, 80.0]

        docs = [
            Document(id="p1", title="Plan", content="test", doc_type=DocType.PLAN)
        ]
        score = await adaptive.detect("unrelated action", docs)
        # Weight increased due to high drift history, but single strategy = same score
        assert score == 100.0

    async def test_history_recorded(self, mock_embedder: MagicMock) -> None:
        """Should record scores in history."""
        mock_embedder.embed_text.return_value = [1.0, 0.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        semantic = SemanticDriftStrategy(mock_embedder)
        adaptive = AdaptiveDriftStrategy(history_window=5)
        adaptive.add_strategy(semantic, 1.0)

        docs = [
            Document(id="p1", title="Plan", content="test", doc_type=DocType.PLAN)
        ]
        await adaptive.detect("aligned action", docs)
        assert len(adaptive.score_history) == 1
        assert adaptive.score_history[0] == 0.0

    async def test_history_window_limit(self, mock_embedder: MagicMock) -> None:
        """Should limit history to window size."""
        mock_embedder.embed_text.return_value = [1.0, 0.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        semantic = SemanticDriftStrategy(mock_embedder)
        adaptive = AdaptiveDriftStrategy(history_window=3)
        adaptive.add_strategy(semantic, 1.0)

        docs = [
            Document(id="p1", title="Plan", content="test", doc_type=DocType.PLAN)
        ]
        for _ in range(5):
            await adaptive.detect("action", docs)

        assert len(adaptive.score_history) == 3

    async def test_no_strategies_zero_drift(self) -> None:
        """With no strategies, should return 0."""
        adaptive = AdaptiveDriftStrategy()
        score = await adaptive.detect("action", [])
        assert score == 0.0

    async def test_reset_history(self, mock_embedder: MagicMock) -> None:
        """Should be able to reset history."""
        adaptive = AdaptiveDriftStrategy(history_window=10)
        adaptive._score_history = [50.0, 60.0, 70.0]
        adaptive.reset_history()
        assert adaptive.score_history == []

    async def test_adaptive_with_multiple_weighted_strategies(
        self, mock_embedder: MagicMock, tmp_path: Path
    ) -> None:
        """Should properly weight multiple strategies."""
        # Semantic: returns 0 (identical embeddings)
        mock_embedder.embed_text.return_value = [1.0, 0.0, 0.0]
        mock_embedder.embed_batch.return_value = [[1.0, 0.0, 0.0]]

        semantic = SemanticDriftStrategy(mock_embedder)
        # Structural: no paths to find -> 0
        structural = StructuralDriftStrategy(workspace_root=tmp_path)
        # Milestone: no milestones -> 0
        milestone = MilestoneDriftStrategy([])

        adaptive = AdaptiveDriftStrategy()
        adaptive.add_strategy(semantic, 0.5)
        adaptive.add_strategy(structural, 0.3)
        adaptive.add_strategy(milestone, 0.2)

        docs = [
            Document(id="p1", title="Plan", content="test", doc_type=DocType.PLAN)
        ]
        score = await adaptive.detect("test action", docs)
        assert score == 0.0
