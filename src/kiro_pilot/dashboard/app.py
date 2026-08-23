"""FastAPI application factory for the Kiro Pilot dashboard."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from kiro_pilot.approval_engine.escalation import EscalationManager
from kiro_pilot.approval_engine.history import ApprovalHistory
from kiro_pilot.config.settings import Settings
from kiro_pilot.core.event_bus import EventBus
from kiro_pilot.dashboard.websocket_manager import WebSocketManager

TEMPLATES_DIR = Path(__file__).parent / "templates"


class EscalationResolution(BaseModel):
    """Request body for resolving an escalation."""

    approved: bool
    reason: str = ""


class ConfigUpdate(BaseModel):
    """Request body for updating configuration."""

    settings: dict[str, Any]


class DashboardDependencies:
    """Container for dashboard dependencies to enable testability."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        approval_history: ApprovalHistory | None = None,
        escalation_manager: EscalationManager | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.event_bus = event_bus or EventBus()
        self.approval_history = approval_history
        self.escalation_manager = escalation_manager
        self.settings = settings or Settings()
        self.start_time = time.time()
        self.ws_manager = WebSocketManager(self.event_bus)
        self.documents: list[dict[str, Any]] = []
        self.drift_reports: list[dict[str, Any]] = []
        self.drift_score: float = 0.0


def create_app(deps: DashboardDependencies | None = None) -> FastAPI:
    """Create the FastAPI application for the dashboard.

    Args:
        deps: Injected dependencies for testability. Uses defaults if None.

    Returns:
        Configured FastAPI application instance.
    """
    if deps is None:
        deps = DashboardDependencies()

    app = FastAPI(
        title="Kiro Pilot Dashboard",
        description="Monitoring dashboard for the Kiro Pilot supervisory agent",
        version="0.1.0",
    )

    # Store deps on app state for access in route handlers
    app.state.deps = deps

    # Subscribe websocket manager to event bus
    deps.ws_manager.subscribe_to_events()

    @app.get("/", response_class=HTMLResponse)
    async def serve_dashboard() -> HTMLResponse:
        """Serve the main dashboard HTML page."""
        template_path = TEMPLATES_DIR / "index.html"
        if template_path.exists():
            content = template_path.read_text()
        else:
            content = "<html><body><h1>Kiro Pilot Dashboard</h1></body></html>"
        return HTMLResponse(content=content)

    @app.get("/api/status")
    async def get_status() -> dict[str, Any]:
        """Return agent status including running state, uptime, and component health."""
        stats = None
        if deps.approval_history:
            stats = deps.approval_history.get_stats()

        return {
            "running": True,
            "uptime_seconds": time.time() - deps.start_time,
            "components": {
                "event_bus": "healthy",
                "approval_engine": "healthy" if deps.approval_history else "not_configured",
                "escalation_manager": (
                    "healthy" if deps.escalation_manager else "not_configured"
                ),
            },
            "approval_stats": {
                "total_approved": stats.total_approved if stats else 0,
                "total_denied": stats.total_denied if stats else 0,
                "total_escalated": stats.total_escalated if stats else 0,
                "approvals_per_minute": stats.approvals_per_minute if stats else 0.0,
            },
        }

    @app.get("/api/decisions")
    async def get_decisions(
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
        action_type: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """Return recent approval decisions with pagination.

        Args:
            page: Page number (1-indexed).
            limit: Number of items per page.
            action_type: Optional filter by action type.
        """
        if not deps.approval_history:
            return {"decisions": [], "total": 0, "page": page, "limit": limit}

        entries = deps.approval_history._entries

        # Filter by action_type if specified
        if action_type:
            entries = [e for e in entries if e.request.action_type == action_type]

        total = len(entries)

        # Paginate (most recent first)
        entries = list(reversed(entries))
        start = (page - 1) * limit
        end = start + limit
        page_entries = entries[start:end]

        decisions = [
            {
                "action_type": entry.request.action_type,
                "source": entry.request.source,
                "risk_level": entry.request.risk_level.value,
                "approved": entry.decision.approved,
                "escalated": entry.decision.escalated,
                "confidence": entry.decision.confidence,
                "reason": entry.decision.reason,
                "timestamp": entry.timestamp,
                "rule_name": entry.rule_name,
            }
            for entry in page_entries
        ]

        return {
            "decisions": decisions,
            "total": total,
            "page": page,
            "limit": limit,
        }

    @app.get("/api/drift")
    async def get_drift() -> dict[str, Any]:
        """Return drift reports including current score and recent reports."""
        return {
            "current_score": deps.drift_score,
            "category": _categorize_drift(deps.drift_score),
            "reports": deps.drift_reports[-20:],
        }

    @app.get("/api/documents")
    async def get_documents() -> dict[str, Any]:
        """Return list of ingested documents with metadata."""
        return {
            "documents": deps.documents,
            "total": len(deps.documents),
        }

    @app.get("/api/escalations")
    async def get_escalations() -> dict[str, Any]:
        """Return pending escalations requiring human input."""
        if not deps.escalation_manager:
            return {"escalations": [], "total": 0}

        pending = deps.escalation_manager.pending_escalations
        escalations = []
        for esc_id, escalation in pending.items():
            formatted = deps.escalation_manager.format_for_dashboard(esc_id)
            if formatted:
                escalations.append(formatted)

        return {
            "escalations": escalations,
            "total": len(escalations),
        }

    @app.post("/api/escalations/{escalation_id}/resolve")
    async def resolve_escalation(
        escalation_id: str, body: EscalationResolution
    ) -> dict[str, Any]:
        """Resolve a pending escalation with human decision.

        Args:
            escalation_id: The ID of the escalation to resolve.
            body: The resolution decision (approved/denied with reason).
        """
        if not deps.escalation_manager:
            return {"success": False, "error": "Escalation manager not configured"}

        from kiro_pilot.core.models import ApprovalDecision

        decision = ApprovalDecision(
            approved=body.approved,
            reason=body.reason,
            confidence=1.0,
            escalated=True,
        )

        success = await deps.escalation_manager.resolve(escalation_id, decision)
        if success:
            return {"success": True, "escalation_id": escalation_id}
        return {"success": False, "error": "Escalation not found or already resolved"}

    @app.post("/api/config")
    async def update_config(body: ConfigUpdate) -> dict[str, Any]:
        """Update configuration settings at runtime.

        Args:
            body: Partial configuration dictionary to merge.
        """
        updated_fields: list[str] = []

        for key, value in body.settings.items():
            if hasattr(deps.settings, key):
                current = getattr(deps.settings, key)
                if isinstance(current, BaseModel) and isinstance(value, dict):
                    # Update nested model fields
                    for field_name, field_value in value.items():
                        if hasattr(current, field_name):
                            object.__setattr__(current, field_name, field_value)
                            updated_fields.append(f"{key}.{field_name}")
                else:
                    object.__setattr__(deps.settings, key, value)
                    updated_fields.append(key)

        return {
            "success": True,
            "updated_fields": updated_fields,
        }

    @app.websocket("/ws/events")
    async def websocket_events(websocket: WebSocket) -> None:
        """WebSocket endpoint for real-time event streaming."""
        await deps.ws_manager.connect(websocket)
        try:
            while True:
                # Keep connection alive, wait for client messages (e.g., ping)
                data = await websocket.receive_text()
                # Echo back as acknowledgment
                if data == "ping":
                    await websocket.send_text("pong")
        except WebSocketDisconnect:
            await deps.ws_manager.disconnect(websocket)
        except Exception:
            await deps.ws_manager.disconnect(websocket)

    return app


def _categorize_drift(score: float) -> str:
    """Categorize drift score into a human-readable label.

    Args:
        score: Drift score 0-100.

    Returns:
        Category string.
    """
    if score <= 30:
        return "Aligned"
    elif score <= 50:
        return "Minor Deviation"
    elif score <= 70:
        return "Significant Drift"
    else:
        return "Off-Track"
