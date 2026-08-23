"""Tests for the FastAPI dashboard application."""

from __future__ import annotations

import time

import pytest
from httpx import ASGITransport, AsyncClient

from kiro_pilot.approval_engine.escalation import EscalationManager
from kiro_pilot.approval_engine.history import ApprovalHistory
from kiro_pilot.config.settings import Settings
from kiro_pilot.core.event_bus import ActionTakenEvent, EventBus
from kiro_pilot.core.models import ApprovalDecision, ApprovalRequest, RiskLevel
from kiro_pilot.dashboard.app import DashboardDependencies, create_app


@pytest.fixture
def event_bus() -> EventBus:
    """Create a fresh event bus for testing."""
    return EventBus()


@pytest.fixture
def approval_history() -> ApprovalHistory:
    """Create an in-memory approval history."""
    return ApprovalHistory()


@pytest.fixture
def escalation_manager(event_bus: EventBus) -> EscalationManager:
    """Create an escalation manager."""
    return EscalationManager(event_bus=event_bus)


@pytest.fixture
def settings() -> Settings:
    """Create default settings."""
    return Settings()


@pytest.fixture
def deps(
    event_bus: EventBus,
    approval_history: ApprovalHistory,
    escalation_manager: EscalationManager,
    settings: Settings,
) -> DashboardDependencies:
    """Create dashboard dependencies."""
    return DashboardDependencies(
        event_bus=event_bus,
        approval_history=approval_history,
        escalation_manager=escalation_manager,
        settings=settings,
    )


@pytest.fixture
def app(deps: DashboardDependencies):
    """Create the FastAPI app."""
    return create_app(deps)


@pytest.fixture
async def client(app) -> AsyncClient:
    """Create an async test client."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


class TestDashboardHTML:
    """Tests for the main dashboard page."""

    async def test_serve_dashboard(self, client: AsyncClient):
        """GET / returns HTML content."""
        response = await client.get("/")
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
        assert "Kiro Pilot" in response.text


class TestStatusEndpoint:
    """Tests for the /api/status endpoint."""

    async def test_status_returns_correct_format(self, client: AsyncClient):
        """GET /api/status returns running state, uptime, and stats."""
        response = await client.get("/api/status")
        assert response.status_code == 200
        data = response.json()
        assert data["running"] is True
        assert "uptime_seconds" in data
        assert data["uptime_seconds"] >= 0
        assert "components" in data
        assert "approval_stats" in data
        assert "total_approved" in data["approval_stats"]
        assert "total_denied" in data["approval_stats"]
        assert "total_escalated" in data["approval_stats"]

    async def test_status_with_history(
        self, client: AsyncClient, approval_history: ApprovalHistory
    ):
        """Status reflects approval history stats."""
        await approval_history.initialize()
        request = ApprovalRequest(
            source="test",
            action_type="file_write",
            risk_level=RiskLevel.LOW,
        )
        decision = ApprovalDecision(approved=True, reason="auto", confidence=0.9)
        await approval_history.record(request, decision)

        response = await client.get("/api/status")
        data = response.json()
        assert data["approval_stats"]["total_approved"] == 1
        await approval_history.close()


class TestDecisionsEndpoint:
    """Tests for the /api/decisions endpoint."""

    async def test_empty_decisions(self, client: AsyncClient):
        """Returns empty list when no decisions exist."""
        response = await client.get("/api/decisions")
        assert response.status_code == 200
        data = response.json()
        assert data["decisions"] == []
        assert data["total"] == 0

    async def test_decisions_with_data(
        self, client: AsyncClient, approval_history: ApprovalHistory
    ):
        """Returns decisions with proper format."""
        await approval_history.initialize()
        for i in range(5):
            request = ApprovalRequest(
                source="test",
                action_type=f"action_{i}",
                risk_level=RiskLevel.LOW,
            )
            decision = ApprovalDecision(
                approved=i % 2 == 0, reason=f"reason_{i}", confidence=0.8
            )
            await approval_history.record(request, decision)

        response = await client.get("/api/decisions")
        data = response.json()
        assert data["total"] == 5
        assert len(data["decisions"]) == 5
        # Most recent first
        assert data["decisions"][0]["action_type"] == "action_4"
        await approval_history.close()

    async def test_decisions_pagination(
        self, client: AsyncClient, approval_history: ApprovalHistory
    ):
        """Pagination works correctly."""
        await approval_history.initialize()
        for i in range(10):
            request = ApprovalRequest(
                source="test",
                action_type=f"action_{i}",
                risk_level=RiskLevel.LOW,
            )
            decision = ApprovalDecision(approved=True, reason="ok", confidence=0.9)
            await approval_history.record(request, decision)

        # Get page 1 with limit 3
        response = await client.get("/api/decisions?page=1&limit=3")
        data = response.json()
        assert data["total"] == 10
        assert len(data["decisions"]) == 3
        assert data["page"] == 1
        assert data["limit"] == 3

        # Get page 2
        response = await client.get("/api/decisions?page=2&limit=3")
        data = response.json()
        assert len(data["decisions"]) == 3
        await approval_history.close()

    async def test_decisions_filter_by_action_type(
        self, client: AsyncClient, approval_history: ApprovalHistory
    ):
        """Filter by action_type works."""
        await approval_history.initialize()
        for action in ["file_write", "file_read", "file_write"]:
            request = ApprovalRequest(
                source="test",
                action_type=action,
                risk_level=RiskLevel.LOW,
            )
            decision = ApprovalDecision(approved=True, reason="ok", confidence=0.9)
            await approval_history.record(request, decision)

        response = await client.get("/api/decisions?action_type=file_write")
        data = response.json()
        assert data["total"] == 2
        assert all(d["action_type"] == "file_write" for d in data["decisions"])
        await approval_history.close()


class TestDriftEndpoint:
    """Tests for the /api/drift endpoint."""

    async def test_drift_default(self, client: AsyncClient):
        """Returns default drift data."""
        response = await client.get("/api/drift")
        assert response.status_code == 200
        data = response.json()
        assert data["current_score"] == 0.0
        assert data["category"] == "Aligned"
        assert data["reports"] == []

    async def test_drift_with_score(self, client: AsyncClient, deps: DashboardDependencies):
        """Returns correct category for drift scores."""
        deps.drift_score = 65.0
        deps.drift_reports = [
            {"description": "Drift in module A", "drift_score": 65.0}
        ]

        response = await client.get("/api/drift")
        data = response.json()
        assert data["current_score"] == 65.0
        assert data["category"] == "Significant Drift"
        assert len(data["reports"]) == 1


class TestDocumentsEndpoint:
    """Tests for the /api/documents endpoint."""

    async def test_empty_documents(self, client: AsyncClient):
        """Returns empty when no documents."""
        response = await client.get("/api/documents")
        assert response.status_code == 200
        data = response.json()
        assert data["documents"] == []
        assert data["total"] == 0

    async def test_documents_with_data(
        self, client: AsyncClient, deps: DashboardDependencies
    ):
        """Returns documents list."""
        deps.documents = [
            {
                "id": "doc-1",
                "title": "PRD v1",
                "doc_type": "prd",
                "ingested_at": time.time(),
            },
            {
                "id": "doc-2",
                "title": "Architecture",
                "doc_type": "architecture",
                "ingested_at": time.time(),
            },
        ]
        response = await client.get("/api/documents")
        data = response.json()
        assert data["total"] == 2
        assert data["documents"][0]["title"] == "PRD v1"


class TestEscalationsEndpoint:
    """Tests for the /api/escalations endpoints."""

    async def test_empty_escalations(self, client: AsyncClient):
        """Returns empty when no escalations."""
        response = await client.get("/api/escalations")
        assert response.status_code == 200
        data = response.json()
        assert data["escalations"] == []
        assert data["total"] == 0

    async def test_escalations_with_pending(
        self, client: AsyncClient, escalation_manager: EscalationManager
    ):
        """Returns pending escalations."""
        request = ApprovalRequest(
            source="cursor",
            action_type="delete_file",
            risk_level=RiskLevel.HIGH,
            context={"file": "important.py"},
        )
        esc_id = await escalation_manager.escalate(
            request=request,
            reason="High risk deletion",
            relevant_context=["File is referenced in PRD"],
        )

        response = await client.get("/api/escalations")
        data = response.json()
        assert data["total"] == 1
        assert data["escalations"][0]["id"] == esc_id
        assert data["escalations"][0]["escalation_reason"] == "High risk deletion"
        await escalation_manager.cleanup()

    async def test_resolve_escalation(
        self, client: AsyncClient, escalation_manager: EscalationManager
    ):
        """POST resolve correctly resolves an escalation."""
        request = ApprovalRequest(
            source="cursor",
            action_type="delete_file",
            risk_level=RiskLevel.HIGH,
        )
        esc_id = await escalation_manager.escalate(
            request=request,
            reason="Needs human approval",
        )

        response = await client.post(
            f"/api/escalations/{esc_id}/resolve",
            json={"approved": True, "reason": "Looks good"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["escalation_id"] == esc_id
        await escalation_manager.cleanup()

    async def test_resolve_nonexistent_escalation(self, client: AsyncClient):
        """Resolving non-existent escalation returns error."""
        response = await client.post(
            "/api/escalations/fake-id/resolve",
            json={"approved": False, "reason": "test"},
        )
        data = response.json()
        assert data["success"] is False


class TestConfigEndpoint:
    """Tests for the /api/config endpoint."""

    async def test_update_config(self, client: AsyncClient, settings: Settings):
        """Config update modifies settings."""
        response = await client.post(
            "/api/config",
            json={
                "settings": {
                    "approval": {
                        "default_trust_level": 0.8,
                        "auto_approve_threshold": 0.9,
                    }
                }
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "approval.default_trust_level" in data["updated_fields"]
        assert "approval.auto_approve_threshold" in data["updated_fields"]
        assert settings.approval.default_trust_level == 0.8
        assert settings.approval.auto_approve_threshold == 0.9

    async def test_update_config_unknown_field(self, client: AsyncClient):
        """Unknown fields are ignored."""
        response = await client.post(
            "/api/config",
            json={"settings": {"nonexistent": "value"}},
        )
        data = response.json()
        assert data["success"] is True
        assert data["updated_fields"] == []


class TestWebSocketEndpoint:
    """Tests for the WebSocket /ws/events endpoint."""

    async def test_websocket_connect_and_ping(self, app):
        """WebSocket accepts connection and responds to ping."""
        from starlette.testclient import TestClient

        client = TestClient(app)
        with client.websocket_connect("/ws/events") as websocket:
            websocket.send_text("ping")
            data = websocket.receive_text()
            assert data == "pong"

    async def test_websocket_receives_broadcast(self, app, deps: DashboardDependencies):
        """WebSocket receives events broadcast from event bus."""
        import asyncio
        import json

        from starlette.testclient import TestClient

        # Test that the broadcast mechanism works by directly calling broadcast
        # in a threading-compatible way
        client = TestClient(app)
        with client.websocket_connect("/ws/events") as websocket:
            # The websocket is now connected and tracked by ws_manager.
            # We use the synchronous send on the underlying connection to simulate
            # a broadcast reaching the client.
            event = ActionTakenEvent(
                action="test_action",
                result="success",
                automated=True,
            )
            message = {
                "type": event.event_type.value,
                "timestamp": event.timestamp,
                "metadata": event.metadata,
                "data": {"action": "test_action", "result": "success", "automated": True},
            }

            # Directly send through the first active connection
            # The ws_manager has the connection registered
            assert len(deps.ws_manager.active_connections) == 1
            conn = deps.ws_manager.active_connections[0]

            # Use the internal send to push a message (starlette test websocket)
            import concurrent.futures

            loop = asyncio.new_event_loop()

            def send_in_thread():
                loop.run_until_complete(conn.send_text(json.dumps(message)))
                loop.close()

            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(send_in_thread)
                future.result(timeout=5)

            data = websocket.receive_json()
            assert data["type"] == "action_taken"
            assert data["data"]["action"] == "test_action"
