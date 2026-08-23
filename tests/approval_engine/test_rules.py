"""Tests for the rule-based approval system."""

from __future__ import annotations

from pathlib import Path

import pytest

from kiro_pilot.approval_engine.rules import (
    Rule,
    RuleAction,
    RuleSet,
    create_default_ruleset,
    get_builtin_rules,
    load_rules_from_yaml,
)
from kiro_pilot.core.models import ApprovalRequest, RiskLevel


# --- Fixtures ---


@pytest.fixture
def ruleset() -> RuleSet:
    """Provide a default ruleset with built-in rules."""
    return create_default_ruleset()


@pytest.fixture
def file_read_request() -> ApprovalRequest:
    """A file read request."""
    return ApprovalRequest(
        source="kiro-vscode",
        action_type="file_read",
        context={"file": "src/main.py"},
        risk_level=RiskLevel.LOW,
    )


@pytest.fixture
def destructive_request() -> ApprovalRequest:
    """A destructive operation request."""
    return ApprovalRequest(
        source="kiro-vscode",
        action_type="terminal_command",
        context={"command": "rm -rf /tmp/project"},
        risk_level=RiskLevel.HIGH,
    )


@pytest.fixture
def network_request() -> ApprovalRequest:
    """A network access request."""
    return ApprovalRequest(
        source="kiro-vscode",
        action_type="network_request",
        context={"url": "https://api.example.com/data"},
        risk_level=RiskLevel.MEDIUM,
    )


@pytest.fixture
def file_write_request() -> ApprovalRequest:
    """A file write request in project."""
    return ApprovalRequest(
        source="kiro-vscode",
        action_type="file_write",
        context={"file": "src/utils.py"},
        risk_level=RiskLevel.LOW,
    )


@pytest.fixture
def terminal_safe_request() -> ApprovalRequest:
    """A safe terminal command."""
    return ApprovalRequest(
        source="kiro-vscode",
        action_type="terminal_command",
        context={"command": "python -m pytest tests/"},
        risk_level=RiskLevel.LOW,
    )


# --- Tests for Rule matching ---


class TestRuleMatching:
    """Test individual rule matching logic."""

    def test_file_read_matches_approve_rule(
        self, ruleset: RuleSet, file_read_request: ApprovalRequest
    ) -> None:
        result = ruleset.evaluate(file_read_request)
        assert result == RuleAction.APPROVE

    def test_destructive_op_matches_escalate_rule(
        self, ruleset: RuleSet, destructive_request: ApprovalRequest
    ) -> None:
        result = ruleset.evaluate(destructive_request)
        assert result == RuleAction.ESCALATE

    def test_network_access_matches_escalate_rule(
        self, ruleset: RuleSet, network_request: ApprovalRequest
    ) -> None:
        result = ruleset.evaluate(network_request)
        assert result == RuleAction.ESCALATE

    def test_file_write_in_project_matches_approve(
        self, ruleset: RuleSet, file_write_request: ApprovalRequest
    ) -> None:
        result = ruleset.evaluate(file_write_request)
        assert result == RuleAction.APPROVE

    def test_safe_terminal_command_matches_approve(
        self, ruleset: RuleSet, terminal_safe_request: ApprovalRequest
    ) -> None:
        result = ruleset.evaluate(terminal_safe_request)
        assert result == RuleAction.APPROVE

    def test_unknown_action_returns_none(self, ruleset: RuleSet) -> None:
        request = ApprovalRequest(
            source="unknown",
            action_type="custom_action_type_xyz",
            context={},
            risk_level=RiskLevel.LOW,
        )
        result = ruleset.evaluate(request)
        assert result is None

    def test_extension_permission_approved(self, ruleset: RuleSet) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="extension_install",
            context={"extension": "prettier"},
            risk_level=RiskLevel.LOW,
        )
        result = ruleset.evaluate(request)
        assert result == RuleAction.APPROVE

    def test_file_delete_escalates(self, ruleset: RuleSet) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="file_delete",
            context={"file": "important.py"},
            risk_level=RiskLevel.HIGH,
        )
        result = ruleset.evaluate(request)
        assert result == RuleAction.ESCALATE

    def test_git_push_force_escalates(self, ruleset: RuleSet) -> None:
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="terminal_command",
            context={"command": "git push --force origin main"},
            risk_level=RiskLevel.HIGH,
        )
        result = ruleset.evaluate(request)
        assert result == RuleAction.ESCALATE


# --- Tests for priority ordering ---


class TestPriorityOrdering:
    """Test that rules are evaluated in priority order."""

    def test_rules_sorted_by_priority(self, ruleset: RuleSet) -> None:
        rules = ruleset.rules
        priorities = [r.priority for r in rules]
        assert priorities == sorted(priorities)

    def test_destructive_before_terminal_approve(self, ruleset: RuleSet) -> None:
        """A destructive terminal command should escalate (priority 10) not approve (priority 70)."""
        request = ApprovalRequest(
            source="kiro-vscode",
            action_type="terminal_command",
            context={"command": "rm -rf /tmp/something"},
            risk_level=RiskLevel.HIGH,
        )
        # The destructive rule (priority 10) should match before terminal approve (priority 70)
        result = ruleset.evaluate(request)
        assert result == RuleAction.ESCALATE

    def test_higher_priority_rule_wins(self) -> None:
        """When two rules match, the one with lower priority number wins."""
        ruleset = RuleSet()
        ruleset.add_rule(
            Rule(
                name="low_priority_approve",
                condition=lambda r: True,
                action=RuleAction.APPROVE,
                priority=100,
            )
        )
        ruleset.add_rule(
            Rule(
                name="high_priority_deny",
                condition=lambda r: True,
                action=RuleAction.DENY,
                priority=10,
            )
        )
        request = ApprovalRequest(
            source="test", action_type="anything", context={}, risk_level=RiskLevel.LOW
        )
        result = ruleset.evaluate(request)
        assert result == RuleAction.DENY

    def test_first_matching_rule_wins(self) -> None:
        """Only the first matching rule in priority order is used."""
        ruleset = RuleSet()
        ruleset.add_rule(
            Rule(
                name="escalate_all",
                condition=lambda r: True,
                action=RuleAction.ESCALATE,
                priority=1,
            )
        )
        ruleset.add_rule(
            Rule(
                name="approve_all",
                condition=lambda r: True,
                action=RuleAction.APPROVE,
                priority=2,
            )
        )
        request = ApprovalRequest(
            source="test", action_type="anything", context={}, risk_level=RiskLevel.LOW
        )
        matching = ruleset.get_matching_rule(request)
        assert matching is not None
        assert matching.name == "escalate_all"


# --- Tests for custom rules ---


class TestCustomRules:
    """Test adding and removing custom rules."""

    def test_add_custom_rule(self) -> None:
        ruleset = RuleSet()
        custom_rule = Rule(
            name="custom_deny_everything",
            condition=lambda r: True,
            action=RuleAction.DENY,
            priority=1,
            description="Deny everything",
        )
        ruleset.add_rule(custom_rule)
        assert len(ruleset.rules) == 1
        assert ruleset.rules[0].name == "custom_deny_everything"

    def test_remove_rule_by_name(self, ruleset: RuleSet) -> None:
        initial_count = len(ruleset.rules)
        ruleset.remove_rule("always_approve_file_read")
        assert len(ruleset.rules) == initial_count - 1
        names = [r.name for r in ruleset.rules]
        assert "always_approve_file_read" not in names

    def test_to_dicts(self, ruleset: RuleSet) -> None:
        dicts = ruleset.to_dicts()
        assert len(dicts) == len(ruleset.rules)
        for d in dicts:
            assert "name" in d
            assert "action" in d
            assert "priority" in d
            assert "description" in d


# --- Tests for YAML rule loading ---


class TestYAMLRuleLoading:
    """Test loading rules from YAML configuration."""

    def test_load_default_rules_yaml(self) -> None:
        yaml_path = Path(__file__).parent.parent.parent / "config" / "approval_rules.yaml"
        rules = load_rules_from_yaml(yaml_path)
        assert len(rules) > 0
        names = [r.name for r in rules]
        assert "escalate_destructive_ops" in names
        assert "always_approve_file_read" in names

    def test_yaml_rules_have_correct_actions(self) -> None:
        yaml_path = Path(__file__).parent.parent.parent / "config" / "approval_rules.yaml"
        rules = load_rules_from_yaml(yaml_path)
        rule_map = {r.name: r for r in rules}

        assert rule_map["escalate_destructive_ops"].action == RuleAction.ESCALATE
        assert rule_map["always_approve_file_read"].action == RuleAction.APPROVE
        assert rule_map["approve_extension_permissions"].action == RuleAction.APPROVE

    def test_yaml_rules_have_priorities(self) -> None:
        yaml_path = Path(__file__).parent.parent.parent / "config" / "approval_rules.yaml"
        rules = load_rules_from_yaml(yaml_path)
        rule_map = {r.name: r for r in rules}

        assert rule_map["escalate_destructive_ops"].priority == 10
        assert rule_map["always_approve_file_read"].priority == 50

    def test_yaml_action_type_match(self) -> None:
        yaml_path = Path(__file__).parent.parent.parent / "config" / "approval_rules.yaml"
        rules = load_rules_from_yaml(yaml_path)
        rule_map = {r.name: r for r in rules}

        request = ApprovalRequest(
            source="test",
            action_type="file_read",
            context={},
            risk_level=RiskLevel.LOW,
        )
        assert rule_map["always_approve_file_read"].condition(request) is True

    def test_yaml_pattern_match(self) -> None:
        yaml_path = Path(__file__).parent.parent.parent / "config" / "approval_rules.yaml"
        rules = load_rules_from_yaml(yaml_path)
        rule_map = {r.name: r for r in rules}

        request = ApprovalRequest(
            source="test",
            action_type="terminal_command",
            context={"command": "rm -rf /tmp/stuff"},
            risk_level=RiskLevel.HIGH,
        )
        assert rule_map["escalate_destructive_ops"].condition(request) is True

    def test_load_nonexistent_yaml_returns_empty(self, tmp_path: Path) -> None:
        rules = load_rules_from_yaml(tmp_path / "nonexistent.yaml")
        assert rules == []

    def test_load_empty_yaml(self, tmp_path: Path) -> None:
        yaml_file = tmp_path / "empty.yaml"
        yaml_file.write_text("")
        rules = load_rules_from_yaml(yaml_file)
        assert rules == []
