"""Abstract base classes defining the core interfaces for Kiro Pilot components."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from kiro_pilot.core.models import (
    ApprovalDecision,
    ApprovalRequest,
    Document,
    DriftReport,
)


class IContextStore(ABC):
    """Interface for the context/knowledge store."""

    @abstractmethod
    async def ingest(self, document: Document) -> None:
        """Ingest a document into the context store."""
        ...

    @abstractmethod
    async def query(self, query: str, top_k: int = 5) -> list[Document]:
        """Query the context store for relevant documents."""
        ...

    @abstractmethod
    async def get_relevant_context(
        self, action_type: str, context: dict[str, Any]
    ) -> list[Document]:
        """Get context relevant to a specific action and its context."""
        ...


class IApprovalEngine(ABC):
    """Interface for the approval decision engine."""

    @abstractmethod
    async def evaluate(self, request: ApprovalRequest) -> ApprovalDecision:
        """Evaluate an approval request and return a decision."""
        ...

    @abstractmethod
    async def get_rules(self) -> list[dict[str, Any]]:
        """Get the current set of approval rules."""
        ...

    @abstractmethod
    async def add_rule(self, rule: dict[str, Any]) -> None:
        """Add a new approval rule."""
        ...


class IDriftDetector(ABC):
    """Interface for detecting drift between planned and actual behavior."""

    @abstractmethod
    async def check_alignment(self) -> DriftReport | None:
        """Check if current state aligns with the plan. Returns None if aligned."""
        ...

    @abstractmethod
    async def get_current_state(self) -> dict[str, Any]:
        """Get the current observed state."""
        ...

    @abstractmethod
    async def compare_to_plan(self, plan: Document) -> DriftReport:
        """Compare current state to a plan document."""
        ...


class IUIAutomation(ABC):
    """Interface for UI automation (Windows-specific behind this abstraction)."""

    @abstractmethod
    async def find_window(self, title_pattern: str) -> Any:
        """Find a window matching the title pattern."""
        ...

    @abstractmethod
    async def click_element(self, element: Any) -> bool:
        """Click a UI element. Returns True if successful."""
        ...

    @abstractmethod
    async def get_screen_state(self) -> dict[str, Any]:
        """Get the current screen state (visible elements, text, etc.)."""
        ...

    @abstractmethod
    async def watch_for_prompts(self) -> Any:
        """Watch for approval prompts or dialogs that need attention."""
        ...


class IDashboard(ABC):
    """Interface for the monitoring dashboard."""

    @abstractmethod
    async def notify(self, message: str, level: str = "info") -> None:
        """Send a notification to the dashboard."""
        ...

    @abstractmethod
    async def get_status(self) -> dict[str, Any]:
        """Get the current system status."""
        ...

    @abstractmethod
    async def escalate_to_human(self, reason: str, context: dict[str, Any]) -> None:
        """Escalate an issue to a human operator."""
        ...
