"""Pluggable drift detection strategies.

Each strategy implements a different approach to detecting drift between
the current state of development and the planned state.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from kiro_pilot.context_store.embedder import Embedder
from kiro_pilot.core.models import Document


class BaseDriftStrategy(ABC):
    """Abstract base class for drift detection strategies."""

    @abstractmethod
    async def detect(self, action: str, context: list[Document]) -> float:
        """Detect drift between the action and the plan context.

        Args:
            action: Description of the current action being performed.
            context: Relevant plan documents from the context store.

        Returns:
            A drift score between 0 and 100:
            - 0 means perfectly aligned with the plan
            - 100 means completely off-track
        """
        ...


class SemanticDriftStrategy(BaseDriftStrategy):
    """Embedding-based drift detection using cosine similarity.

    Embeds the current action description and compares it against the
    embeddings of plan context documents. Low similarity indicates high drift.
    """

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder

    async def detect(self, action: str, context: list[Document]) -> float:
        """Detect drift using semantic similarity.

        Embeds the action and each context document, computes cosine similarity,
        and returns a drift score inversely proportional to the best match.

        Args:
            action: Description of the current action.
            context: Relevant plan documents.

        Returns:
            Drift score 0-100. Low similarity = high drift.
        """
        if not context:
            # No context to compare against - assume moderate drift
            return 50.0

        action_embedding = self._embedder.embed_text(action)

        # Get embeddings for all context documents
        context_texts = [doc.content for doc in context]
        context_embeddings = self._embedder.embed_batch(context_texts)

        if not context_embeddings:
            return 50.0

        # Find the best (highest) cosine similarity
        best_similarity = max(
            self._cosine_similarity(action_embedding, ctx_emb)
            for ctx_emb in context_embeddings
        )

        # Convert similarity to drift score:
        # similarity 1.0 -> drift 0
        # similarity 0.0 -> drift 100
        # similarity -1.0 -> drift 100
        drift_score = (1.0 - max(best_similarity, 0.0)) * 100.0
        return min(max(drift_score, 0.0), 100.0)

    @staticmethod
    def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
        """Compute cosine similarity between two vectors."""
        if len(vec_a) != len(vec_b):
            return 0.0

        dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = math.sqrt(sum(a * a for a in vec_a))
        norm_b = math.sqrt(sum(b * b for b in vec_b))

        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0

        return dot_product / (norm_a * norm_b)


class StructuralDriftStrategy(BaseDriftStrategy):
    """Structural drift detection based on expected files/modules.

    Checks if files and modules mentioned in the plan context actually
    exist in the workspace. Missing expected files indicate drift.
    """

    def __init__(self, workspace_root: str | Path) -> None:
        self._workspace_root = Path(workspace_root)

    async def detect(self, action: str, context: list[Document]) -> float:
        """Detect structural drift by checking expected files exist.

        Extracts file/module references from plan context and checks
        if they exist in the workspace.

        Args:
            action: Description of the current action.
            context: Relevant plan documents.

        Returns:
            Drift score 0-100. More missing expected files = higher drift.
        """
        if not context:
            return 0.0

        expected_paths = self._extract_expected_paths(context)
        if not expected_paths:
            return 0.0

        existing_count = sum(
            1 for path in expected_paths
            if (self._workspace_root / path).exists()
        )

        # Ratio of found files to expected files
        completion_ratio = existing_count / len(expected_paths)

        # Convert to drift score: all found = 0, none found = 100
        drift_score = (1.0 - completion_ratio) * 100.0
        return min(max(drift_score, 0.0), 100.0)

    def _extract_expected_paths(self, context: list[Document]) -> list[str]:
        """Extract file paths mentioned in plan documents.

        Looks for common path patterns in document content.
        """
        import re

        paths: list[str] = []
        # Match patterns like src/module/file.py, tests/test_foo.py, etc.
        path_pattern = re.compile(
            r"(?:^|\s)((?:src|tests|lib|app|config|docs)/[\w/.-]+\.(?:py|ts|js|yaml|yml|json|md))",
            re.MULTILINE,
        )

        for doc in context:
            matches = path_pattern.findall(doc.content)
            paths.extend(matches)

        return list(set(paths))


class MilestoneDriftStrategy(BaseDriftStrategy):
    """Milestone-based drift detection.

    Checks the timeline and ordering of implementation against plan milestones.
    If milestones are being completed out of order or are significantly behind
    schedule, drift score increases.
    """

    def __init__(self, milestones: list[dict[str, Any]] | None = None) -> None:
        """Initialize with a list of milestones.

        Args:
            milestones: List of milestone dicts with keys:
                - name: milestone name
                - keywords: list of keywords associated with the milestone
                - order: expected order (1-based)
                - completed: whether the milestone is complete
        """
        self._milestones = milestones or []

    def set_milestones(self, milestones: list[dict[str, Any]]) -> None:
        """Update the milestones list."""
        self._milestones = milestones

    async def detect(self, action: str, context: list[Document]) -> float:
        """Detect milestone drift.

        Checks if the current action relates to the next expected milestone
        in sequence. Working on later milestones before earlier ones are
        complete indicates drift.

        Args:
            action: Description of the current action.
            context: Relevant plan documents (used for additional context).

        Returns:
            Drift score 0-100.
        """
        if not self._milestones:
            return 0.0

        # Find the next expected milestone (first incomplete one)
        next_expected_order = self._get_next_expected_order()

        if next_expected_order is None:
            # All milestones complete - no drift
            return 0.0

        action_lower = action.lower()

        # Find which milestone the current action relates to
        matched_milestone_order = self._find_matching_milestone_order(action_lower)

        if matched_milestone_order is None:
            # Action doesn't match any milestone - moderate drift
            return 40.0

        # Calculate drift based on how far ahead/behind the action is
        order_diff = abs(matched_milestone_order - next_expected_order)
        total_milestones = len(self._milestones)

        if total_milestones <= 1:
            return 0.0

        # Normalize: working on correct milestone = 0, skipping all = 100
        drift_score = (order_diff / (total_milestones - 1)) * 100.0
        return min(max(drift_score, 0.0), 100.0)

    def _find_matching_milestone_order(self, action_lower: str) -> int | None:
        """Find which milestone order the action matches."""
        for milestone in self._milestones:
            keywords = milestone.get("keywords", [])
            if any(kw.lower() in action_lower for kw in keywords):
                return milestone.get("order", 0)
        return None

    def _get_next_expected_order(self) -> int | None:
        """Get the order of the next incomplete milestone."""
        incomplete = [
            m for m in self._milestones
            if not m.get("completed", False)
        ]
        if not incomplete:
            return None
        # Return the lowest order among incomplete milestones
        return min(m.get("order", 0) for m in incomplete)


class AdaptiveDriftStrategy(BaseDriftStrategy):
    """Adaptive drift strategy that combines multiple strategies with dynamic weights.

    Combines semantic, structural, and milestone strategies. Weights are adjusted
    based on project tracking history: if the project has been tracking well,
    strictness is relaxed; if drifting, strictness increases.
    """

    def __init__(
        self,
        strategies: list[tuple[BaseDriftStrategy, float]] | None = None,
        history_window: int = 10,
    ) -> None:
        """Initialize with weighted strategies.

        Args:
            strategies: List of (strategy, initial_weight) tuples.
                Weights will be normalized to sum to 1.0.
            history_window: Number of recent scores to consider for adaptation.
        """
        self._strategies: list[tuple[BaseDriftStrategy, float]] = strategies or []
        self._history_window = history_window
        self._score_history: list[float] = []

    def add_strategy(self, strategy: BaseDriftStrategy, weight: float) -> None:
        """Add a strategy with its initial weight."""
        self._strategies.append((strategy, weight))

    async def detect(self, action: str, context: list[Document]) -> float:
        """Detect drift using weighted combination of all strategies.

        Weights are adjusted based on recent score history before combining.

        Args:
            action: Description of the current action.
            context: Relevant plan documents.

        Returns:
            Weighted drift score 0-100.
        """
        if not self._strategies:
            return 0.0

        # Get scores from all strategies
        scores: list[tuple[float, float]] = []
        for strategy, weight in self._strategies:
            score = await strategy.detect(action, context)
            adjusted_weight = self._adjust_weight(weight)
            scores.append((score, adjusted_weight))

        # Compute weighted average
        total_weight = sum(w for _, w in scores)
        if total_weight == 0.0:
            return 0.0

        weighted_score = sum(s * w for s, w in scores) / total_weight

        # Record in history for future adaptation
        self._score_history.append(weighted_score)
        if len(self._score_history) > self._history_window:
            self._score_history = self._score_history[-self._history_window:]

        return min(max(weighted_score, 0.0), 100.0)

    def _adjust_weight(self, base_weight: float) -> float:
        """Adjust weight based on tracking history.

        If recent scores are low (good tracking), reduce sensitivity (lower weight).
        If recent scores are high (drifting), increase sensitivity (higher weight).
        """
        if not self._score_history:
            return base_weight

        recent_avg = sum(self._score_history) / len(self._score_history)

        # Scale factor: recent_avg=0 -> 0.7x, recent_avg=50 -> 1.0x, recent_avg=100 -> 1.5x
        scale_factor = 0.7 + (recent_avg / 100.0) * 0.8
        return base_weight * scale_factor

    @property
    def score_history(self) -> list[float]:
        """Return the recent score history."""
        return list(self._score_history)

    def reset_history(self) -> None:
        """Reset the score history."""
        self._score_history = []
