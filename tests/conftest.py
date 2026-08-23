"""Shared test fixtures for Kiro Pilot tests."""

from __future__ import annotations

import pytest

from kiro_pilot.core.event_bus import EventBus
from kiro_pilot.core.models import ApprovalRequest, Document, DocType, RiskLevel
from kiro_pilot.config.settings import Settings


@pytest.fixture
def event_bus() -> EventBus:
    """Provide a fresh EventBus instance for testing."""
    return EventBus(max_history=100)


@pytest.fixture
def sample_document() -> Document:
    """Provide a sample document for testing."""
    return Document(
        id="doc-001",
        title="Test Architecture Document",
        content="This document describes the system architecture.",
        doc_type=DocType.ARCHITECTURE,
        metadata={"author": "test", "version": "1.0"},
    )


@pytest.fixture
def sample_documents() -> list[Document]:
    """Provide a list of sample documents for testing."""
    return [
        Document(
            id="doc-001",
            title="Product Requirements",
            content="The system shall support automated approvals.",
            doc_type=DocType.PRD,
            metadata={"priority": "high"},
        ),
        Document(
            id="doc-002",
            title="System Architecture",
            content="The architecture uses an event-driven approach.",
            doc_type=DocType.ARCHITECTURE,
            metadata={"version": "2.0"},
        ),
        Document(
            id="doc-003",
            title="Implementation Plan",
            content="Phase 1: Core infrastructure. Phase 2: UI automation.",
            doc_type=DocType.PLAN,
            metadata={"status": "approved"},
        ),
    ]


@pytest.fixture
def sample_approval_request() -> ApprovalRequest:
    """Provide a sample approval request for testing."""
    return ApprovalRequest(
        source="kiro-vscode",
        action_type="file_create",
        context={"file": "src/main.py", "reason": "initial scaffold"},
        risk_level=RiskLevel.LOW,
    )


@pytest.fixture
def sample_config() -> Settings:
    """Provide a sample configuration for testing."""
    return Settings()
