"""Rule-based approval system with configurable rules and priority ordering."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

from kiro_pilot.core.models import ApprovalRequest


class RuleAction(StrEnum):
    """Action to take when a rule matches."""

    APPROVE = "approve"
    DENY = "deny"
    ESCALATE = "escalate"


@dataclass
class Rule:
    """A single approval rule."""

    name: str
    condition: Callable[[ApprovalRequest], bool]
    action: RuleAction
    priority: int = 100
    description: str = ""


@dataclass
class RuleSet:
    """Manages an ordered set of approval rules. Lower priority number = evaluated first."""

    _rules: list[Rule] = field(default_factory=list)

    @property
    def rules(self) -> list[Rule]:
        """Return rules sorted by priority (lower number = higher priority)."""
        return sorted(self._rules, key=lambda r: r.priority)

    def add_rule(self, rule: Rule) -> None:
        """Add a rule to the set."""
        self._rules.append(rule)

    def remove_rule(self, name: str) -> None:
        """Remove a rule by name."""
        self._rules = [r for r in self._rules if r.name != name]

    def evaluate(self, request: ApprovalRequest) -> RuleAction | None:
        """Evaluate rules in priority order. First matching rule wins. Returns None if no match."""
        for rule in self.rules:
            if rule.condition(request):
                return rule.action
        return None

    def get_matching_rule(self, request: ApprovalRequest) -> Rule | None:
        """Get the first matching rule for a request."""
        for rule in self.rules:
            if rule.condition(request):
                return rule
        return None

    def to_dicts(self) -> list[dict[str, Any]]:
        """Serialize rules to a list of dicts (excluding non-serializable condition)."""
        return [
            {
                "name": r.name,
                "action": r.action.value,
                "priority": r.priority,
                "description": r.description,
            }
            for r in self.rules
        ]


# --- Built-in rule conditions ---


def _is_file_read(request: ApprovalRequest) -> bool:
    """Match file read operations."""
    return request.action_type in ("file_read", "file_open", "file_view")


def _is_file_write_in_project(request: ApprovalRequest) -> bool:
    """Match file write operations within the project directory."""
    if request.action_type not in ("file_write", "file_create", "file_edit"):
        return False
    file_path = request.context.get("file", "")
    # Not writing to system paths or user home
    return not file_path.startswith(("/etc", "/usr", "/bin", "/sbin", "C:\\Windows"))


def _is_terminal_in_project(request: ApprovalRequest) -> bool:
    """Match terminal/command operations within project scope."""
    if request.action_type not in ("terminal_command", "shell_execute", "command_run"):
        return False
    command = request.context.get("command", "")
    # Approve common dev commands
    safe_patterns = [
        r"^(npm|yarn|pnpm)\s+(install|run|test|build)",
        r"^pip\s+(install|list|show)",
        r"^python\s+-m\s+(pytest|ruff|mypy|black)",
        r"^(git\s+(status|log|diff|branch|checkout))",
        r"^(ls|cat|echo|pwd|cd|mkdir)",
        r"^(cargo|go|dotnet)\s+(build|test|run)",
    ]
    return any(re.match(pattern, command) for pattern in safe_patterns)


def _is_destructive_op(request: ApprovalRequest) -> bool:
    """Match destructive operations that should be escalated."""
    command = request.context.get("command", "")
    action = request.action_type

    destructive_patterns = [
        r"rm\s+-rf",
        r"rm\s+-r",
        r"rmdir",
        r"format\b",
        r"delete\b",
        r"drop\s+(table|database)",
        r"truncate\b",
        r"git\s+push\s+--force",
        r"git\s+reset\s+--hard",
    ]

    if any(re.search(pattern, command, re.IGNORECASE) for pattern in destructive_patterns):
        return True

    if action in ("file_delete", "directory_delete", "destructive_operation"):
        return True

    return False


def _is_network_access(request: ApprovalRequest) -> bool:
    """Match network access operations."""
    return request.action_type in (
        "network_request",
        "http_request",
        "api_call",
        "download",
        "upload",
    )


def _is_extension_permission(request: ApprovalRequest) -> bool:
    """Match VS Code extension permission requests."""
    return request.action_type in (
        "extension_install",
        "extension_enable",
        "extension_permission",
    )


# --- Built-in rules ---


def get_builtin_rules() -> list[Rule]:
    """Get the default built-in rules."""
    return [
        Rule(
            name="escalate_destructive_ops",
            condition=_is_destructive_op,
            action=RuleAction.ESCALATE,
            priority=10,
            description="Escalate destructive operations (rm -rf, format, delete)",
        ),
        Rule(
            name="escalate_network_access",
            condition=_is_network_access,
            action=RuleAction.ESCALATE,
            priority=20,
            description="Escalate network access requests for review",
        ),
        Rule(
            name="always_approve_file_read",
            condition=_is_file_read,
            action=RuleAction.APPROVE,
            priority=50,
            description="Always approve file read operations",
        ),
        Rule(
            name="approve_file_write_in_project",
            condition=_is_file_write_in_project,
            action=RuleAction.APPROVE,
            priority=60,
            description="Approve file write operations within the project directory",
        ),
        Rule(
            name="approve_terminal_in_project",
            condition=_is_terminal_in_project,
            action=RuleAction.APPROVE,
            priority=70,
            description="Approve safe terminal commands within the project",
        ),
        Rule(
            name="approve_extension_permissions",
            condition=_is_extension_permission,
            action=RuleAction.APPROVE,
            priority=80,
            description="Approve VS Code extension permission requests",
        ),
    ]


def create_default_ruleset() -> RuleSet:
    """Create a RuleSet with all built-in rules."""
    ruleset = RuleSet()
    for rule in get_builtin_rules():
        ruleset.add_rule(rule)
    return ruleset


# --- YAML rule loading ---


def _build_condition_from_yaml(
    condition_type: str, condition_value: str
) -> Callable[[ApprovalRequest], bool]:
    """Build a condition callable from YAML rule definition."""
    if condition_type == "action_type_match":
        action_types = [v.strip() for v in condition_value.split(",")]

        def action_match(request: ApprovalRequest) -> bool:
            return request.action_type in action_types

        return action_match

    elif condition_type == "pattern_match":
        pattern = condition_value

        def pattern_match(request: ApprovalRequest) -> bool:
            command = request.context.get("command", "")
            return bool(re.search(pattern, command, re.IGNORECASE))

        return pattern_match

    elif condition_type == "risk_level_match":
        levels = [v.strip().lower() for v in condition_value.split(",")]

        def risk_match(request: ApprovalRequest) -> bool:
            return request.risk_level.value in levels

        return risk_match

    else:
        # Unknown condition type - never matches
        return lambda _: False


def load_rules_from_yaml(path: str | Path) -> list[Rule]:
    """Load rules from a YAML configuration file."""
    path = Path(path)
    if not path.exists():
        return []

    with open(path) as f:
        data = yaml.safe_load(f)

    if not data or "rules" not in data:
        return []

    rules: list[Rule] = []
    for rule_def in data["rules"]:
        condition = _build_condition_from_yaml(
            rule_def["condition_type"],
            rule_def["condition_value"],
        )
        action = RuleAction(rule_def["action"].lower())
        rules.append(
            Rule(
                name=rule_def["name"],
                condition=condition,
                action=action,
                priority=rule_def.get("priority", 100),
                description=rule_def.get("description", ""),
            )
        )
    return rules
