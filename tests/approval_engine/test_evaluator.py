"""Tests for the approval engine evaluator (full decision pipeline)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from kiro_pilot.approval_engine.evaluator import ApprovalEngine
from kiro_pilot.approval_engine.history import ApprovalHistory
from kiro_pilot.approval_engine.rules import create_default_ruleset
from kiro_pilot.config.settings import ApprovalConfig
from kiro_pilot.core.event_bus import EventBus
from kiro_pilot.core.interfaces import IContextStore
from kiro_pilot.core.models import (
    ApprovalDecision,
    ApprovalRequest,
    DocType,
    Document,
    RiskLevel,
)


# --- Fixtures ---


@pytest.fixture
def config() -> ApprovalConfig:
    """Provide approval configuration."""
    return ApprovalConfig(
        auto_approve_threshold=0.8,
        escalation_threshold=0.4,
        default_trust_level=0.5,
        max_auto_approvals_per_minute=10,
    )


@pytest.fixture
def mock_context_store() -> AsyncMock:
    """Provide a mock context store."""
    store = AsyncMock(spec=IContextStore)
    store.query = AsyncMock(return_value=[])
    store.get_relevant_context = AsyncMock(return_value=[])
    store.ingest = AsyncMock()
    return store


@pytest.fixture
def event_bus() -> EventBus:
    """Provide a fresh event bus."""
    return EventBus()


@pytest.fixture
def history() -> ApprovalHistory:
    """Provide an in-memory history."""
    return ApprovalHistory()


@pytest.fixture
def engine(
    config: ApprovalConfig,
    mock_context_store: AsyncMock,
    event_bus: EventBus,
    history: ApprovalHistory,
) -> ApprovalEngine:
    """Provide a fully configured approval engine."""
    return ApprovalEngine(
        config=config,
        context_store=mock_context_store,
        event_bus=event_bus,
        history=history,
    )


@pytest.fixture
def engine_no_context(
    config: ApprovalConfig,
    event_bus: EventBus,
    history: ApprovalHistory,
) -> ApprovalEngine:
    """Provide an engine without context store."""
    return ApprovalEngine(
        config=config,
        context_store=None,
        event_bus=event_bus,
        history=history,
    )


# --- Tests for auto-approve cases ---


class TestAutoApproveCases:
    """Test that safe operations are auto-approved by rules."""

    async def test_file_read_auto_approved(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="file_read",
            context={"file": "src/main.py"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is True
        assert decision.confidence == 1.0
        assert decision.escalated is False

    async def test_file_write_auto_approved(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="file_write",
            context={"file": "src/utils.py"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is True

    async def test_safe_terminal_command_approved(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="terminal_command",
            context={"command": "python -m pytest tests/"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is True

    async def test_extension_install_approved(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="extension_install",
            context={"extension": "prettier"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is True


# --- Tests for escalation cases ---


class TestEscalationCases:
    """Test that dangerous operations trigger escalation."""

    async def test_destructive_op_escalates(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="terminal_command",
            context={"command": "rm -rf /tmp/project"},
            risk_level=RiskLevel.HIGH,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is False
        assert decision.escalated is True

    async def test_network_access_escalates(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="network_request",
            context={"url": "https://api.example.com"},
            risk_level=RiskLevel.MEDIUM,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is False
        assert decision.escalated is True

    async def test_git_force_push_escalates(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="terminal_command",
            context={"command": "git push --force origin main"},
            risk_level=RiskLevel.HIGH,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is False
        assert decision.escalated is True

    async def test_file_delete_escalates(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="file_delete",
            context={"file": "important_data.db"},
            risk_level=RiskLevel.HIGH,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is False
        assert decision.escalated is True


# --- Tests for context-aware decisions ---


class TestContextAwareDecisions:
    """Test context-aware evaluation using mock context store."""

    async def test_high_context_match_approves(
        self, engine: ApprovalEngine, mock_context_store: AsyncMock
    ) -> None:
        """When many relevant documents are found, confidence is high and action is approved."""
        # Return 5 matching documents (max_docs=5, so confidence = 1.0)
        mock_context_store.get_relevant_context.return_value = [
            Document(
                id=f"doc-{i}",
                title=f"Plan Doc {i}",
                content=f"Relevant context about the action {i}",
                doc_type=DocType.PLAN,
            )
            for i in range(5)
        ]

        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="custom_action_xyz",
            context={"detail": "some custom operation"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is True
        assert decision.confidence >= 0.8

    async def test_low_context_match_escalates(
        self, engine: ApprovalEngine, mock_context_store: AsyncMock
    ) -> None:
        """When very few documents match, confidence is low and action is escalated."""
        # Return 1 document out of max 5 (confidence = 0.2 < escalation_threshold 0.4)
        mock_context_store.get_relevant_context.return_value = [
            Document(
                id="doc-1",
                title="Vaguely related doc",
                content="Some content",
                doc_type=DocType.PLAN,
            )
        ]

        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="custom_action_xyz",
            context={"detail": "unusual operation"},
            risk_level=RiskLevel.MEDIUM,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is False
        assert decision.escalated is True

    async def test_medium_context_match_approves_with_logging(
        self, engine: ApprovalEngine, mock_context_store: AsyncMock
    ) -> None:
        """When moderate documents match, approve with logging (between thresholds)."""
        # Return 3 documents (confidence = 0.6, between 0.4 and 0.8)
        mock_context_store.get_relevant_context.return_value = [
            Document(
                id=f"doc-{i}",
                title=f"Related Doc {i}",
                content=f"Moderate relevance {i}",
                doc_type=DocType.PRD,
            )
            for i in range(3)
        ]

        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="custom_action_xyz",
            context={"detail": "moderate operation"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is True
        assert 0.4 <= decision.confidence < 0.8
        assert decision.escalated is False

    async def test_no_context_store_uses_default_trust(
        self, engine_no_context: ApprovalEngine
    ) -> None:
        """Without context store, fall back to default trust level."""
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="custom_action_xyz",
            context={"detail": "unknown operation"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine_no_context.evaluate(request)
        # default_trust_level is 0.5, between 0.4 and 0.8 -> approve with logging
        assert decision.approved is True
        assert decision.confidence == 0.5

    async def test_no_relevant_context_found(
        self, engine: ApprovalEngine, mock_context_store: AsyncMock
    ) -> None:
        """When context store returns no documents, use default trust."""
        mock_context_store.get_relevant_context.return_value = []

        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="custom_action_xyz",
            context={"detail": "no matching plan"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        # Default trust is 0.5, between thresholds -> approve with moderate confidence
        assert decision.approved is True
        assert decision.confidence == 0.5


# --- Tests for rate limiting ---


class TestRateLimiting:
    """Test rate limiting behavior."""

    async def test_rate_limit_blocks_auto_approvals(self, engine: ApprovalEngine) -> None:
        """When too many approvals happen in a minute, further requests are denied."""
        # Make 10 rapid file read requests (all auto-approved)
        for _ in range(10):
            request = ApprovalRequest(
                source="kiro-vscode",
                action_type="file_read",
                context={"file": "src/file.py"},
                risk_level=RiskLevel.LOW,
            )
            await engine.evaluate(request)

        # 11th request should be rate limited
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="file_read",
            context={"file": "src/another.py"},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is False
        assert decision.escalated is True
        assert "rate limit" in decision.reason.lower()


# --- Tests for rule management via IApprovalEngine interface ---


class TestRuleManagement:
    """Test get_rules and add_rule interface methods."""

    async def test_get_rules_returns_dicts(self, engine: ApprovalEngine) -> None:
        rules = await engine.get_rules()
        assert isinstance(rules, list)
        assert len(rules) > 0
        assert all("name" in r for r in rules)
        assert all("action" in r for r in rules)

    async def test_add_rule(self, engine: ApprovalEngine) -> None:
        await engine.add_rule(
            {
                "name": "custom_deny_test",
                "condition_type": "action_type_match",
                "condition_value": "custom_action_test",
                "action": "deny",
                "priority": 5,
                "description": "Deny custom test actions",
            }
        )
        rules = await engine.get_rules()
        names = [r["name"] for r in rules]
        assert "custom_deny_test" in names

    async def test_added_rule_is_effective(self, engine: ApprovalEngine) -> None:
        await engine.add_rule(
            {
                "name": "deny_custom_xyz",
                "condition_type": "action_type_match",
                "condition_value": "custom_xyz",
                "action": "deny",
                "priority": 1,
                "description": "Deny custom_xyz actions",
            }
        )
        request = ApprovalRequest(
            source="test",
            action_type="custom_xyz",
            context={},
            risk_level=RiskLevel.LOW,
        )
        decision = await engine.evaluate(request)
        assert decision.approved is False
        assert decision.escalated is False


# --- Tests for history recording ---


class TestHistoryRecording:
    """Test that decisions are recorded in history."""

    async def test_decisions_are_recorded(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="file_read",
            context={"file": "test.py"},
            risk_level=RiskLevel.LOW,
        )
        await engine.evaluate(request)

        recent = engine.history.get_recent(10)
        assert len(recent) == 1
        assert recent[0].request.action_type == "file_read"
        assert recent[0].decision.approved is True

    async def test_rule_name_recorded(self, engine: ApprovalEngine) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="file_read",
            context={"file": "test.py"},
            risk_level=RiskLevel.LOW,
        )
        await engine.evaluate(request)

        recent = engine.history.get_recent(10)
        assert recent[0].rule_name == "always_approve_file_read"
