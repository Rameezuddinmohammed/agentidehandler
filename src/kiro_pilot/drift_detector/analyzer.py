"""Drift analyzer that monitors AI agent actions and compares against plan.

Implements the IDriftDetector interface. Uses the context store to find
relevant plan sections and computes semantic distance between current
actions and the intended plan.
"""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from typing import Any

from kiro_pilot.config.settings import DriftConfig
from kiro_pilot.context_store.embedder import Embedder
from kiro_pilot.context_store.store import ContextStore
from kiro_pilot.core.interfaces import IDriftDetector
from kiro_pilot.core.models import Document, DriftReport
from kiro_pilot.drift_detector.strategies import (
    BaseDriftStrategy,
    SemanticDriftStrategy,
)


class DriftAnalyzer(IDriftDetector):
    """Monitors what the AI agent is building and compares against the plan.

    Uses the context store to find relevant plan sections and computes
    semantic distance between current actions and the intended direction.
    """

    def __init__(
        self,
        context_store: ContextStore,
        embedder: Embedder,
        config: DriftConfig | None = None,
        workspace_root: str | Path | None = None,
        strategy: BaseDriftStrategy | None = None,
    ) -> None:
        """Initialize the drift analyzer.

        Args:
            context_store: Context store for querying plan documents.
            embedder: Embedder for computing semantic similarity.
            config: Drift detection configuration.
            workspace_root: Root directory of the workspace to analyze.
            strategy: Optional custom drift detection strategy.
        """
        self._context_store = context_store
        self._embedder = embedder
        self._config = config or DriftConfig()
        self._workspace_root = Path(workspace_root) if workspace_root else Path.cwd()
        self._strategy = strategy or SemanticDriftStrategy(embedder)

    async def check_alignment(
        self, current_action_description: str | None = None
    ) -> DriftReport | None:
        """Check if current action aligns with the plan.

        Takes a description of what is currently being done and compares
        against plan documents. Uses context store to find relevant plan
        sections and computes semantic distance.

        Args:
            current_action_description: Description of the current action.
                If None, attempts to infer from workspace state.

        Returns:
            DriftReport with severity score (0-100), or None if perfectly aligned.
        """
        if current_action_description is None:
            # Try to infer action from recent git activity
            state = await self.get_current_state()
            current_action_description = state.get(
                "recent_activity", "Unknown activity"
            )

        # Query context store for relevant plan sections
        relevant_docs = await self._context_store.query(
            current_action_description, top_k=5
        )

        # Compute drift score using the strategy
        drift_score = await self._strategy.detect(
            current_action_description, relevant_docs
        )

        # Map score to severity label
        severity = self._score_to_severity(drift_score)

        # Build planned vs actual comparison
        planned_content = (
            relevant_docs[0].content[:200] if relevant_docs else "No plan found"
        )
        planned_vs_actual = {
            "planned": planned_content,
            "actual": current_action_description,
            "drift_score": drift_score,
        }

        # Generate recommendation
        recommendation = self._generate_recommendation(drift_score, severity)

        # Return None if perfectly aligned (score < threshold converted to 0-1 scale)
        threshold_score = self._config.drift_threshold * 100
        if drift_score <= threshold_score:
            return None

        return DriftReport(
            severity=severity,
            description=f"Drift score: {drift_score:.1f}/100. Current action may deviate from plan.",
            planned_vs_actual=planned_vs_actual,
            recommendation=recommendation,
        )

    async def get_current_state(self) -> dict[str, Any]:
        """Get the current workspace state.

        Reads the current workspace file tree and recent git log
        to understand what has been built so far.

        Returns:
            Dict with file_tree, recent_commits, and recent_activity.
        """
        state: dict[str, Any] = {
            "workspace_root": str(self._workspace_root),
            "file_tree": [],
            "recent_commits": [],
            "recent_activity": "",
        }

        # Get file tree (limited depth)
        state["file_tree"] = self._get_file_tree()

        # Get recent git log
        state["recent_commits"] = await self._get_git_log()

        # Summarize recent activity from commits
        if state["recent_commits"]:
            state["recent_activity"] = "; ".join(
                commit.get("message", "") for commit in state["recent_commits"][:3]
            )
        else:
            state["recent_activity"] = "No recent git activity detected"

        return state

    async def compare_to_plan(
        self, plan: Document | None = None
    ) -> list[DriftReport]:
        """Comprehensive comparison of current state vs plan milestones.

        Extracts key milestones/features from ingested plan docs and checks
        which ones appear to be completed vs pending.

        Args:
            plan: Optional specific plan document to compare against.
                If None, queries the context store for plan documents.

        Returns:
            List of DriftReport items, one per identified milestone.
        """
        # Get plan documents
        if plan is not None:
            plan_docs = [plan]
        else:
            plan_docs = await self._context_store.query(
                "implementation plan milestones features phases",
                top_k=10,
            )

        if not plan_docs:
            return [
                DriftReport(
                    severity="unknown",
                    description="No plan documents found in context store.",
                    planned_vs_actual={"planned": "N/A", "actual": "N/A"},
                    recommendation="Ingest plan/PRD documents into the context store.",
                )
            ]

        # Get current state
        state = await self.get_current_state()
        current_files = state.get("file_tree", [])
        recent_activity = state.get("recent_activity", "")

        reports: list[DriftReport] = []

        for doc in plan_docs:
            # For each plan document, check alignment of current state
            drift_score = await self._strategy.detect(
                recent_activity if recent_activity else "current workspace state",
                [doc],
            )

            severity = self._score_to_severity(drift_score)

            reports.append(
                DriftReport(
                    severity=severity,
                    description=(
                        f"Comparison with '{doc.title}': "
                        f"drift score {drift_score:.1f}/100"
                    ),
                    planned_vs_actual={
                        "planned": doc.content[:300],
                        "actual_files": current_files[:20],
                        "recent_activity": recent_activity,
                        "drift_score": drift_score,
                    },
                    recommendation=self._generate_recommendation(
                        drift_score, severity
                    ),
                )
            )

        return reports

    def _get_file_tree(self, max_depth: int = 3) -> list[str]:
        """Get workspace file tree up to a maximum depth.

        Args:
            max_depth: Maximum directory depth to traverse.

        Returns:
            List of relative file paths.
        """
        files: list[str] = []
        try:
            for path in self._workspace_root.rglob("*"):
                # Check depth
                relative = path.relative_to(self._workspace_root)
                if len(relative.parts) > max_depth:
                    continue
                # Skip hidden and common ignore directories
                if any(part.startswith(".") for part in relative.parts):
                    continue
                if any(
                    part in ("node_modules", "__pycache__", ".git", "venv", ".venv")
                    for part in relative.parts
                ):
                    continue
                if path.is_file():
                    files.append(str(relative))
        except (PermissionError, OSError):
            pass
        return sorted(files)[:100]  # Limit to prevent huge lists

    async def _get_git_log(self, max_entries: int = 10) -> list[dict[str, str]]:
        """Get recent git log entries.

        Args:
            max_entries: Maximum number of log entries to retrieve.

        Returns:
            List of dicts with 'hash' and 'message' keys.
        """
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                ["git", "log", f"--max-count={max_entries}", "--oneline"],
                capture_output=True,
                text=True,
                cwd=str(self._workspace_root),
                timeout=5,
            )
            if result.returncode != 0:
                return []

            commits: list[dict[str, str]] = []
            for line in result.stdout.strip().split("\n"):
                if line:
                    parts = line.split(" ", 1)
                    commits.append({
                        "hash": parts[0],
                        "message": parts[1] if len(parts) > 1 else "",
                    })
            return commits
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            return []

    @staticmethod
    def _score_to_severity(score: float) -> str:
        """Map a drift score to a severity label.

        Args:
            score: Drift score 0-100.

        Returns:
            Severity string: "aligned", "minor", "significant", or "off_track".
        """
        if score <= 30:
            return "aligned"
        elif score <= 50:
            return "minor"
        elif score <= 70:
            return "significant"
        else:
            return "off_track"

    @staticmethod
    def _generate_recommendation(score: float, severity: str) -> str:
        """Generate a recommendation based on drift score.

        Args:
            score: Drift score 0-100.
            severity: Severity label.

        Returns:
            Recommendation string.
        """
        if severity == "aligned":
            return "Development is aligned with the plan. Continue as planned."
        elif severity == "minor":
            return (
                "Minor deviation detected. Review plan to ensure current work "
                "still contributes to stated goals."
            )
        elif severity == "significant":
            return (
                "Significant drift detected. Consider pausing to review the plan "
                "and re-align current work with project objectives."
            )
        else:
            return (
                "Development appears off-track. Immediate review recommended. "
                "Consider discussing with stakeholders before proceeding."
            )
