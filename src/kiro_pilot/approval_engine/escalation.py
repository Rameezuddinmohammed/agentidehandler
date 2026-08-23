"""Escalation management for decisions requiring human input."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from kiro_pilot.core.event_bus import EscalationEvent, EventBus
from kiro_pilot.core.models import ApprovalDecision, ApprovalRequest


class EscalationStatus(StrEnum):
    """Status of a pending escalation."""

    PENDING = "pending"
    RESOLVED = "resolved"
    TIMED_OUT = "timed_out"


@dataclass
class PendingEscalation:
    """A pending escalation waiting for human resolution."""

    id: str
    request: ApprovalRequest
    reason: str
    relevant_context: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    status: EscalationStatus = EscalationStatus.PENDING
    resolution: ApprovalDecision | None = None
    timeout_seconds: float = 300.0


class EscalationManager:
    """Manages escalations that require human decision-making.

    When a decision requires human input, publishes an EscalationEvent to the event bus,
    formats context for dashboard display, tracks pending escalations with unique IDs,
    and supports timeout-based auto-decisions.
    """

    def __init__(
        self,
        event_bus: EventBus,
        default_timeout: float = 300.0,
        default_timeout_action: str = "deny",
    ) -> None:
        """Initialize the escalation manager.

        Args:
            event_bus: Event bus for publishing escalation events.
            default_timeout: Default timeout in seconds for pending escalations.
            default_timeout_action: Action to take on timeout ('deny' or 'approve').
        """
        self._event_bus = event_bus
        self._default_timeout = default_timeout
        self._default_timeout_action = default_timeout_action
        self._pending: dict[str, PendingEscalation] = {}
        self._timeout_tasks: dict[str, asyncio.Task[None]] = {}

    @property
    def pending_escalations(self) -> dict[str, PendingEscalation]:
        """Get all pending escalations."""
        return dict(self._pending)

    async def escalate(
        self,
        request: ApprovalRequest,
        reason: str,
        relevant_context: list[str] | None = None,
        timeout: float | None = None,
    ) -> str:
        """Create a new escalation and publish event.

        Args:
            request: The original approval request.
            reason: Why this was escalated.
            relevant_context: Relevant plan/PRD context snippets.
            timeout: Custom timeout, or use default.

        Returns:
            The unique escalation ID.
        """
        escalation_id = str(uuid.uuid4())
        timeout_seconds = timeout if timeout is not None else self._default_timeout

        escalation = PendingEscalation(
            id=escalation_id,
            request=request,
            reason=reason,
            relevant_context=relevant_context or [],
            timeout_seconds=timeout_seconds,
        )
        self._pending[escalation_id] = escalation

        # Publish escalation event
        event = EscalationEvent(
            reason=reason,
            urgency=self._urgency_from_risk(request.risk_level.value),
            context={
                "escalation_id": escalation_id,
                "action_type": request.action_type,
                "source": request.source,
                "request_context": request.context,
                "relevant_context": relevant_context or [],
                "risk_level": request.risk_level.value,
            },
        )
        await self._event_bus.publish(event)

        # Start timeout task
        task = asyncio.create_task(self._timeout_handler(escalation_id, timeout_seconds))
        self._timeout_tasks[escalation_id] = task

        return escalation_id

    async def resolve(
        self,
        escalation_id: str,
        decision: ApprovalDecision,
    ) -> bool:
        """Resolve a pending escalation with a human decision.

        Args:
            escalation_id: The escalation to resolve.
            decision: The human's decision.

        Returns:
            True if resolved successfully, False if not found or already resolved.
        """
        if escalation_id not in self._pending:
            return False

        escalation = self._pending[escalation_id]
        if escalation.status != EscalationStatus.PENDING:
            return False

        escalation.status = EscalationStatus.RESOLVED
        escalation.resolution = decision

        # Cancel timeout task
        if escalation_id in self._timeout_tasks:
            self._timeout_tasks[escalation_id].cancel()
            del self._timeout_tasks[escalation_id]

        return True

    async def get_escalation(self, escalation_id: str) -> PendingEscalation | None:
        """Get a pending escalation by ID."""
        return self._pending.get(escalation_id)

    def format_for_dashboard(self, escalation_id: str) -> dict[str, Any] | None:
        """Format escalation context for dashboard display.

        Returns a dictionary with human-readable information about
        what action is being requested, why it was escalated, and
        relevant plan context.
        """
        escalation = self._pending.get(escalation_id)
        if not escalation:
            return None

        return {
            "id": escalation.id,
            "status": escalation.status.value,
            "action": {
                "type": escalation.request.action_type,
                "source": escalation.request.source,
                "context": escalation.request.context,
                "risk_level": escalation.request.risk_level.value,
            },
            "escalation_reason": escalation.reason,
            "relevant_context": escalation.relevant_context,
            "created_at": escalation.created_at,
            "timeout_seconds": escalation.timeout_seconds,
            "time_remaining": max(
                0.0,
                escalation.timeout_seconds - (time.time() - escalation.created_at),
            ),
        }

    async def _timeout_handler(self, escalation_id: str, timeout: float) -> None:
        """Handle timeout for a pending escalation."""
        try:
            await asyncio.sleep(timeout)
        except asyncio.CancelledError:
            return

        if escalation_id not in self._pending:
            return

        escalation = self._pending[escalation_id]
        if escalation.status != EscalationStatus.PENDING:
            return

        # Apply timeout action
        escalation.status = EscalationStatus.TIMED_OUT
        if self._default_timeout_action == "approve":
            escalation.resolution = ApprovalDecision(
                approved=True,
                reason="Auto-approved on escalation timeout",
                confidence=0.3,
                escalated=True,
            )
        else:
            escalation.resolution = ApprovalDecision(
                approved=False,
                reason="Auto-denied on escalation timeout",
                confidence=1.0,
                escalated=True,
            )

        # Clean up
        if escalation_id in self._timeout_tasks:
            del self._timeout_tasks[escalation_id]

    @staticmethod
    def _urgency_from_risk(risk_level: str) -> str:
        """Convert risk level to urgency string."""
        mapping = {
            "low": "low",
            "medium": "normal",
            "high": "high",
            "critical": "critical",
        }
        return mapping.get(risk_level, "normal")

    async def cleanup(self) -> None:
        """Cancel all pending timeout tasks."""
        for task in self._timeout_tasks.values():
            task.cancel()
        self._timeout_tasks.clear()
