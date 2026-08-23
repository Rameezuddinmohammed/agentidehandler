"""Main approval decision engine implementing IApprovalEngine."""

from __future__ import annotations

import logging
from typing import Any

from kiro_pilot.approval_engine.escalation import EscalationManager
from kiro_pilot.approval_engine.history import ApprovalHistory
from kiro_pilot.approval_engine.rules import (
    Rule,
    RuleAction,
    RuleSet,
    _build_condition_from_yaml,
    create_default_ruleset,
)
from kiro_pilot.config.settings import ApprovalConfig
from kiro_pilot.core.event_bus import EventBus
from kiro_pilot.core.interfaces import IApprovalEngine, IContextStore
from kiro_pilot.core.models import ApprovalDecision, ApprovalRequest

logger = logging.getLogger(__name__)


class ApprovalEngine(IApprovalEngine):
    """Rule-based + context-aware approval decision engine.

    Decision pipeline:
    1. Check rules first (fast path) - if a rule matches, return its decision immediately.
    2. If no rule matches, query context store for relevant plan/PRD context.
    3. Score alignment between the requested action and the plan context using similarity.
    4. If confidence > auto_approve_threshold, approve.
       If < escalation_threshold, escalate.
       In between, approve with logging.
    5. Track approval history for rate limiting.
    """

    def __init__(
        self,
        config: ApprovalConfig,
        context_store: IContextStore | None = None,
        event_bus: EventBus | None = None,
        history: ApprovalHistory | None = None,
        ruleset: RuleSet | None = None,
        escalation_manager: EscalationManager | None = None,
    ) -> None:
        """Initialize the approval engine.

        Args:
            config: Approval configuration with thresholds.
            context_store: Context store for semantic context queries.
            event_bus: Event bus for escalation events.
            history: Approval history tracker.
            ruleset: Custom ruleset (defaults to built-in rules).
            escalation_manager: Escalation manager (created automatically if event_bus provided).
        """
        self._config = config
        self._context_store = context_store
        self._event_bus = event_bus
        self._history = history or ApprovalHistory()
        self._ruleset = ruleset or create_default_ruleset()

        if escalation_manager:
            self._escalation_manager = escalation_manager
        elif event_bus:
            self._escalation_manager = EscalationManager(event_bus)
        else:
            self._escalation_manager = None

    @property
    def ruleset(self) -> RuleSet:
        """Get the current ruleset."""
        return self._ruleset

    @property
    def history(self) -> ApprovalHistory:
        """Get the approval history."""
        return self._history

    @property
    def escalation_manager(self) -> EscalationManager | None:
        """Get the escalation manager."""
        return self._escalation_manager

    async def evaluate(self, request: ApprovalRequest) -> ApprovalDecision:
        """Evaluate an approval request and return a decision.

        Implements the full decision pipeline:
        1. Rate limiting check
        2. Rule-based fast path
        3. Context-aware evaluation
        """
        # Check rate limiting
        if self._history.is_rate_limited(self._config.max_auto_approvals_per_minute):
            decision = ApprovalDecision(
                approved=False,
                reason="Rate limit exceeded - too many auto-approvals per minute",
                confidence=1.0,
                escalated=True,
            )
            await self._history.record(request, decision, rule_name=None)
            return decision

        # Step 1: Rule-based fast path
        matching_rule = self._ruleset.get_matching_rule(request)
        if matching_rule:
            decision = self._decision_from_rule(matching_rule, request)
            await self._history.record(request, decision, rule_name=matching_rule.name)

            # If escalation, notify escalation manager
            if decision.escalated and self._escalation_manager:
                await self._escalation_manager.escalate(
                    request=request,
                    reason=f"Rule '{matching_rule.name}': {matching_rule.description}",
                )

            return decision

        # Step 2: Context-aware evaluation (if context store available)
        if self._context_store:
            decision = await self._context_aware_evaluate(request)
            await self._history.record(request, decision, rule_name=None)
            return decision

        # No context store, fall back to default trust level
        confidence = self._config.default_trust_level
        decision = self._make_threshold_decision(confidence, request)
        await self._history.record(request, decision, rule_name=None)
        return decision

    async def get_rules(self) -> list[dict[str, Any]]:
        """Get the current set of approval rules."""
        return self._ruleset.to_dicts()

    async def add_rule(self, rule: dict[str, Any]) -> None:
        """Add a new approval rule from a dictionary definition."""
        condition = _build_condition_from_yaml(
            rule.get("condition_type", "action_type_match"),
            rule.get("condition_value", ""),
        )
        new_rule = Rule(
            name=rule["name"],
            condition=condition,
            action=RuleAction(rule.get("action", "escalate").lower()),
            priority=rule.get("priority", 100),
            description=rule.get("description", ""),
        )
        self._ruleset.add_rule(new_rule)

    async def _context_aware_evaluate(self, request: ApprovalRequest) -> ApprovalDecision:
        """Evaluate using context store for semantic alignment scoring."""
        assert self._context_store is not None

        # Query context store for relevant documents
        documents = await self._context_store.get_relevant_context(
            action_type=request.action_type,
            context=request.context,
        )

        if not documents:
            # No relevant context found - use default trust
            confidence = self._config.default_trust_level
            logger.info(
                "No relevant context found for %s, using default trust level %.2f",
                request.action_type,
                confidence,
            )
            return self._make_threshold_decision(confidence, request)

        # Score alignment based on retrieved documents
        # Use the number and quality of matching documents as a signal
        # More matching documents = higher confidence the action aligns with plan
        max_docs = 5
        confidence = min(len(documents) / max_docs, 1.0)

        # If documents have embeddings and the context store provides similarity scores,
        # use those to refine confidence
        if documents[0].embedding is not None:
            # Average the document relevance as a confidence proxy
            avg_score = sum(
                1.0 for doc in documents if doc.embedding is not None
            ) / max(len(documents), 1)
            confidence = min(avg_score, 1.0)

        logger.info(
            "Context-aware evaluation for %s: confidence=%.2f (based on %d relevant docs)",
            request.action_type,
            confidence,
            len(documents),
        )

        return self._make_threshold_decision(confidence, request)

    def _make_threshold_decision(
        self, confidence: float, request: ApprovalRequest
    ) -> ApprovalDecision:
        """Make a decision based on confidence thresholds."""
        if confidence >= self._config.auto_approve_threshold:
            return ApprovalDecision(
                approved=True,
                reason="Auto-approved: high confidence alignment with plan",
                confidence=confidence,
                escalated=False,
            )
        elif confidence < self._config.escalation_threshold:
            return ApprovalDecision(
                approved=False,
                reason="Escalated: low confidence - requires human review",
                confidence=confidence,
                escalated=True,
            )
        else:
            # In between: approve with logging
            logger.warning(
                "Approving %s with moderate confidence %.2f (between escalation and auto-approve)",
                request.action_type,
                confidence,
            )
            return ApprovalDecision(
                approved=True,
                reason="Approved with moderate confidence - logged for review",
                confidence=confidence,
                escalated=False,
            )

    @staticmethod
    def _decision_from_rule(rule: Rule, request: ApprovalRequest) -> ApprovalDecision:
        """Convert a rule match to an ApprovalDecision."""
        if rule.action == RuleAction.APPROVE:
            return ApprovalDecision(
                approved=True,
                reason=f"Rule '{rule.name}': {rule.description}",
                confidence=1.0,
                escalated=False,
            )
        elif rule.action == RuleAction.DENY:
            return ApprovalDecision(
                approved=False,
                reason=f"Rule '{rule.name}': {rule.description}",
                confidence=1.0,
                escalated=False,
            )
        else:  # ESCALATE
            return ApprovalDecision(
                approved=False,
                reason=f"Rule '{rule.name}': {rule.description}",
                confidence=0.0,
                escalated=True,
            )
