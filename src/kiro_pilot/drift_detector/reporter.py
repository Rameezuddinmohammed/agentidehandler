"""Drift reporter for formatting and publishing drift reports.

Calculates overall drift scores, categorizes drift severity,
and publishes events to the event bus when thresholds are exceeded.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from kiro_pilot.config.settings import DriftConfig
from kiro_pilot.core.event_bus import DriftDetectedEvent, EventBus
from kiro_pilot.core.models import DriftReport


class DriftCategory(StrEnum):
    """Drift severity categories."""

    ALIGNED = "ALIGNED"
    MINOR_DEVIATION = "MINOR_DEVIATION"
    SIGNIFICANT_DRIFT = "SIGNIFICANT_DRIFT"
    OFF_TRACK = "OFF_TRACK"


class DriftReporter:
    """Formats drift reports and publishes events when thresholds are exceeded.

    Calculates overall drift scores as weighted averages of strategy scores,
    categorizes drift severity, and publishes DriftDetectedEvent to the event
    bus when the configured threshold is exceeded.
    """

    def __init__(
        self,
        event_bus: EventBus,
        config: DriftConfig | None = None,
    ) -> None:
        """Initialize the drift reporter.

        Args:
            event_bus: Event bus for publishing drift events.
            config: Drift detection configuration with threshold settings.
        """
        self._event_bus = event_bus
        self._config = config or DriftConfig()

    def categorize_drift(self, score: float) -> DriftCategory:
        """Categorize a drift score into a severity category.

        Categories:
        - ALIGNED: 0-30
        - MINOR_DEVIATION: 30-50
        - SIGNIFICANT_DRIFT: 50-70
        - OFF_TRACK: 70-100

        Args:
            score: Drift score 0-100.

        Returns:
            DriftCategory enum value.
        """
        if score <= 30:
            return DriftCategory.ALIGNED
        elif score <= 50:
            return DriftCategory.MINOR_DEVIATION
        elif score <= 70:
            return DriftCategory.SIGNIFICANT_DRIFT
        else:
            return DriftCategory.OFF_TRACK

    def calculate_overall_score(
        self, strategy_scores: list[tuple[str, float, float]]
    ) -> float:
        """Calculate overall drift score as weighted average.

        Args:
            strategy_scores: List of (strategy_name, score, weight) tuples.

        Returns:
            Weighted average drift score 0-100.
        """
        if not strategy_scores:
            return 0.0

        total_weight = sum(weight for _, _, weight in strategy_scores)
        if total_weight == 0.0:
            return 0.0

        weighted_sum = sum(score * weight for _, score, weight in strategy_scores)
        return min(max(weighted_sum / total_weight, 0.0), 100.0)

    def format_report(self, report: DriftReport) -> dict[str, Any]:
        """Format a drift report for dashboard display.

        Args:
            report: The drift report to format.

        Returns:
            Dict suitable for dashboard rendering with additional metadata.
        """
        drift_score = report.planned_vs_actual.get("drift_score", 0.0)
        category = self.categorize_drift(float(drift_score))

        return {
            "severity": report.severity,
            "category": category.value,
            "description": report.description,
            "drift_score": drift_score,
            "planned": report.planned_vs_actual.get("planned", ""),
            "actual": report.planned_vs_actual.get("actual", ""),
            "recommendation": report.recommendation,
            "threshold": self._config.drift_threshold * 100,
            "exceeds_threshold": float(drift_score)
            > self._config.drift_threshold * 100,
        }

    async def report(self, report: DriftReport) -> dict[str, Any]:
        """Process a drift report: format, categorize, and publish if needed.

        If the drift score exceeds the configured threshold, publishes a
        DriftDetectedEvent to the event bus.

        Args:
            report: The drift report to process.

        Returns:
            Formatted report dict.
        """
        formatted = self.format_report(report)
        drift_score = float(formatted.get("drift_score", 0.0))

        # Publish event if threshold exceeded
        threshold_score = self._config.drift_threshold * 100
        if drift_score > threshold_score:
            await self._publish_drift_event(report, drift_score)

        return formatted

    async def report_multiple(
        self, reports: list[DriftReport]
    ) -> list[dict[str, Any]]:
        """Process multiple drift reports.

        Args:
            reports: List of drift reports to process.

        Returns:
            List of formatted report dicts.
        """
        results: list[dict[str, Any]] = []
        for r in reports:
            formatted = await self.report(r)
            results.append(formatted)
        return results

    async def _publish_drift_event(
        self, report: DriftReport, drift_score: float
    ) -> None:
        """Publish a DriftDetectedEvent to the event bus.

        Args:
            report: The drift report that triggered the event.
            drift_score: The numerical drift score.
        """
        event = DriftDetectedEvent(
            severity=report.severity,
            description=report.description,
            planned=report.planned_vs_actual.get("planned", ""),
            actual=report.planned_vs_actual.get("actual", ""),
            metadata={
                "drift_score": drift_score,
                "recommendation": report.recommendation,
            },
        )
        await self._event_bus.publish(event)
