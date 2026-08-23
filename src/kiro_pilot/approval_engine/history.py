"""Approval history tracking with SQLite persistence and rate limiting."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import aiosqlite

from kiro_pilot.core.models import ApprovalDecision, ApprovalRequest


@dataclass
class HistoryEntry:
    """A single entry in the approval history."""

    request: ApprovalRequest
    decision: ApprovalDecision
    timestamp: float = field(default_factory=time.time)
    rule_name: str | None = None


@dataclass
class ApprovalStats:
    """Statistics about approval decisions."""

    total_approved: int = 0
    total_denied: int = 0
    total_escalated: int = 0
    approvals_per_minute: float = 0.0
    escalation_rate: float = 0.0


class ApprovalHistory:
    """Records all approval decisions with timestamps and provides stats.

    Persists to SQLite for audit trail. Supports in-memory mode for testing.
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        """Initialize history.

        Args:
            db_path: Path to SQLite database. None for in-memory database.
                     Defaults to ~/.kiro-pilot/history.db if not specified.
        """
        if db_path is None:
            self._db_path = ":memory:"
        else:
            self._db_path = str(db_path)
            # Ensure parent directory exists
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)

        self._entries: list[HistoryEntry] = []
        self._db: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        """Initialize the database connection and create tables."""
        self._db = await aiosqlite.connect(self._db_path)
        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS approval_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                source TEXT NOT NULL,
                action_type TEXT NOT NULL,
                risk_level TEXT NOT NULL,
                approved INTEGER NOT NULL,
                escalated INTEGER NOT NULL,
                confidence REAL NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                rule_name TEXT,
                context_json TEXT NOT NULL DEFAULT '{}'
            )
        """)
        await self._db.execute("""
            CREATE INDEX IF NOT EXISTS idx_history_timestamp
            ON approval_history(timestamp)
        """)
        await self._db.commit()

    async def close(self) -> None:
        """Close the database connection."""
        if self._db:
            await self._db.close()
            self._db = None

    async def record(
        self,
        request: ApprovalRequest,
        decision: ApprovalDecision,
        rule_name: str | None = None,
    ) -> None:
        """Record a decision in history."""
        import json

        entry = HistoryEntry(
            request=request,
            decision=decision,
            timestamp=time.time(),
            rule_name=rule_name,
        )
        self._entries.append(entry)

        if self._db:
            await self._db.execute(
                """
                INSERT INTO approval_history
                    (timestamp, source, action_type, risk_level, approved,
                     escalated, confidence, reason, rule_name, context_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.timestamp,
                    request.source,
                    request.action_type,
                    request.risk_level.value,
                    int(decision.approved),
                    int(decision.escalated),
                    decision.confidence,
                    decision.reason,
                    rule_name,
                    json.dumps(request.context),
                ),
            )
            await self._db.commit()

    def get_recent(self, count: int = 10) -> list[HistoryEntry]:
        """Get the most recent history entries."""
        return self._entries[-count:]

    def get_approvals_per_minute(self) -> float:
        """Calculate the current approval rate per minute."""
        now = time.time()
        one_minute_ago = now - 60.0
        recent_approvals = [
            e
            for e in self._entries
            if e.timestamp >= one_minute_ago and e.decision.approved
        ]
        return float(len(recent_approvals))

    def is_rate_limited(self, max_per_minute: int) -> bool:
        """Check if the approval rate exceeds the limit."""
        return self.get_approvals_per_minute() >= max_per_minute

    def get_stats(self) -> ApprovalStats:
        """Calculate approval statistics."""
        total = len(self._entries)
        if total == 0:
            return ApprovalStats()

        approved = sum(1 for e in self._entries if e.decision.approved)
        denied = sum(
            1 for e in self._entries if not e.decision.approved and not e.decision.escalated
        )
        escalated = sum(1 for e in self._entries if e.decision.escalated)

        approvals_per_minute = self.get_approvals_per_minute()
        escalation_rate = escalated / total if total > 0 else 0.0

        return ApprovalStats(
            total_approved=approved,
            total_denied=denied,
            total_escalated=escalated,
            approvals_per_minute=approvals_per_minute,
            escalation_rate=escalation_rate,
        )

    async def query_history(
        self,
        action_type: str | None = None,
        source: str | None = None,
        limit: int = 50,
    ) -> list[HistoryEntry]:
        """Query history entries with optional filters."""
        results = self._entries

        if action_type:
            results = [e for e in results if e.request.action_type == action_type]

        if source:
            results = [e for e in results if e.request.source == source]

        return results[-limit:]
