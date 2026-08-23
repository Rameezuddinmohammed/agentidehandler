"""Tests for approval history recording, stats, and persistence."""

from __future__ import annotations

import time

import pytest

from kiro_pilot.approval_engine.history import ApprovalHistory, ApprovalStats, HistoryEntry
from kiro_pilot.core.models import ApprovalDecision, ApprovalRequest, RiskLevel


# --- Fixtures ---


@pytest.fixture
def history() -> ApprovalHistory:
    """Provide an in-memory history instance."""
    return ApprovalHistory()


@pytest.fixture
def sample_request() -> ApprovalRequest:
    """Provide a sample approval request."""
    return ApprovalRequest(
        source="kiro-vscode",
        action_type="file_read",
        context={"file": "src/main.py"},
        risk_level=RiskLevel.LOW,
    )


@pytest.fixture
def approved_decision() -> ApprovalDecision:
    """Provide an approved decision."""
    return ApprovalDecision(
        approved=True,
        reason="Auto-approved by rule",
        confidence=1.0,
        escalated=False,
    )


@pytest.fixture
def denied_decision() -> ApprovalDecision:
    """Provide a denied decision."""
    return ApprovalDecision(
        approved=False,
        reason="Denied by rule",
        confidence=1.0,
        escalated=False,
    )


@pytest.fixture
def escalated_decision() -> ApprovalDecision:
    """Provide an escalated decision."""
    return ApprovalDecision(
        approved=False,
        reason="Escalated for review",
        confidence=0.3,
        escalated=True,
    )


# --- Tests for recording ---


class TestRecording:
    """Test recording approval decisions."""

    async def test_record_single_decision(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
    ) -> None:
        await history.record(sample_request, approved_decision, rule_name="test_rule")
        entries = history.get_recent(10)
        assert len(entries) == 1
        assert entries[0].request == sample_request
        assert entries[0].decision == approved_decision
        assert entries[0].rule_name == "test_rule"

    async def test_record_multiple_decisions(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
        denied_decision: ApprovalDecision,
    ) -> None:
        await history.record(sample_request, approved_decision)
        await history.record(sample_request, denied_decision)
        entries = history.get_recent(10)
        assert len(entries) == 2

    async def test_get_recent_limits_count(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
    ) -> None:
        for _ in range(20):
            await history.record(sample_request, approved_decision)
        entries = history.get_recent(5)
        assert len(entries) == 5

    async def test_entries_have_timestamps(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
    ) -> None:
        before = time.time()
        await history.record(sample_request, approved_decision)
        after = time.time()
        entries = history.get_recent(1)
        assert before <= entries[0].timestamp <= after


# --- Tests for stats calculation ---


class TestStatsCalculation:
    """Test statistics calculations."""

    async def test_empty_stats(self, history: ApprovalHistory) -> None:
        stats = history.get_stats()
        assert stats.total_approved == 0
        assert stats.total_denied == 0
        assert stats.total_escalated == 0
        assert stats.approvals_per_minute == 0.0
        assert stats.escalation_rate == 0.0

    async def test_stats_counts(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
        denied_decision: ApprovalDecision,
        escalated_decision: ApprovalDecision,
    ) -> None:
        await history.record(sample_request, approved_decision)
        await history.record(sample_request, approved_decision)
        await history.record(sample_request, denied_decision)
        await history.record(sample_request, escalated_decision)

        stats = history.get_stats()
        assert stats.total_approved == 2
        assert stats.total_denied == 1
        assert stats.total_escalated == 1

    async def test_escalation_rate(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
        escalated_decision: ApprovalDecision,
    ) -> None:
        await history.record(sample_request, approved_decision)
        await history.record(sample_request, escalated_decision)

        stats = history.get_stats()
        assert stats.escalation_rate == 0.5

    async def test_approvals_per_minute(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
    ) -> None:
        # Record 5 approvals now
        for _ in range(5):
            await history.record(sample_request, approved_decision)

        assert history.get_approvals_per_minute() == 5.0


# --- Tests for rate limiting ---


class TestRateLimiting:
    """Test rate limiting functionality."""

    async def test_not_rate_limited_below_threshold(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
    ) -> None:
        for _ in range(5):
            await history.record(sample_request, approved_decision)
        assert history.is_rate_limited(10) is False

    async def test_rate_limited_at_threshold(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
    ) -> None:
        for _ in range(10):
            await history.record(sample_request, approved_decision)
        assert history.is_rate_limited(10) is True

    async def test_denied_decisions_dont_count(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        denied_decision: ApprovalDecision,
    ) -> None:
        for _ in range(15):
            await history.record(sample_request, denied_decision)
        assert history.is_rate_limited(10) is False


# --- Tests for SQLite persistence ---


class TestSQLitePersistence:
    """Test SQLite persistence using in-memory database."""

    async def test_initialize_creates_table(self) -> None:
        history = ApprovalHistory()
        await history.initialize()
        # Should not raise
        await history.close()

    async def test_persist_and_retrieve(self) -> None:
        history = ApprovalHistory()
        await history.initialize()

        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="file_read",
            context={"file": "test.py"},
            risk_level=RiskLevel.LOW,
        )
        decision = ApprovalDecision(
            approved=True,
            reason="Test approval",
            confidence=1.0,
            escalated=False,
        )
        await history.record(request, decision, rule_name="test_rule")

        # Verify the in-memory entries
        entries = history.get_recent(10)
        assert len(entries) == 1
        assert entries[0].decision.approved is True

        await history.close()

    async def test_persistence_with_file_path(self, tmp_path) -> None:
        db_path = tmp_path / "test_history.db"
        history = ApprovalHistory(db_path=db_path)
        await history.initialize()

        request = ApprovalRequest(
            source="test",
            action_type="file_write",
            context={"file": "output.txt"},
            risk_level=RiskLevel.LOW,
        )
        decision = ApprovalDecision(
            approved=True,
            reason="Persisted",
            confidence=0.9,
            escalated=False,
        )
        await history.record(request, decision)
        await history.close()

        # Verify file was created
        assert db_path.exists()

    async def test_multiple_records_persisted(self) -> None:
        history = ApprovalHistory()
        await history.initialize()

        for i in range(5):
            request = ApprovalRequest(
                source="test",
                action_type=f"action_{i}",
                context={"index": i},
                risk_level=RiskLevel.LOW,
            )
            decision = ApprovalDecision(
                approved=True,
                reason=f"Record {i}",
                confidence=0.8,
                escalated=False,
            )
            await history.record(request, decision)

        entries = history.get_recent(10)
        assert len(entries) == 5

        await history.close()


# --- Tests for querying history ---


class TestQueryHistory:
    """Test querying history entries."""

    async def test_query_by_action_type(
        self,
        history: ApprovalHistory,
        approved_decision: ApprovalDecision,
    ) -> None:
        request1 = ApprovalRequest(
            source="test", action_type="file_read", context={}, risk_level=RiskLevel.LOW
        )
        request2 = ApprovalRequest(
            source="test", action_type="file_write", context={}, risk_level=RiskLevel.LOW
        )
        await history.record(request1, approved_decision)
        await history.record(request2, approved_decision)
        await history.record(request1, approved_decision)

        results = await history.query_history(action_type="file_read")
        assert len(results) == 2

    async def test_query_by_source(
        self,
        history: ApprovalHistory,
        approved_decision: ApprovalDecision,
    ) -> None:
        request1 = ApprovalRequest(
            source="kiro-vscode", action_type="file_read", context={}, risk_level=RiskLevel.LOW
        )
        request2 = ApprovalRequest(
            source="other-tool", action_type="file_read", context={}, risk_level=RiskLevel.LOW
        )
        await history.record(request1, approved_decision)
        await history.record(request2, approved_decision)

        results = await history.query_history(source="kiro-vscode")
        assert len(results) == 1
        assert results[0].request.source == "kiro-vscode"

    async def test_query_with_limit(
        self,
        history: ApprovalHistory,
        sample_request: ApprovalRequest,
        approved_decision: ApprovalDecision,
    ) -> None:
        for _ in range(20):
            await history.record(sample_request, approved_decision)

        results = await history.query_history(limit=5)
        assert len(results) == 5
