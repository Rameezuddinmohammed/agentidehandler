"""Tests for shared Pydantic models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kiro_pilot.core.models import (
    ApprovalDecision,
    ApprovalRequest,
    DocType,
    Document,
    DriftReport,
    RiskLevel,
)


class TestDocument:
    """Tests for the Document model."""

    def test_create_document(self, sample_document: Document) -> None:
        """Test creating a document with all fields."""
        assert sample_document.id == "doc-001"
        assert sample_document.title == "Test Architecture Document"
        assert sample_document.doc_type == DocType.ARCHITECTURE
        assert sample_document.metadata == {"author": "test", "version": "1.0"}
        assert sample_document.embedding is None

    def test_document_with_embedding(self) -> None:
        """Test creating a document with an embedding vector."""
        doc = Document(
            id="doc-002",
            title="With Embedding",
            content="Some content",
            doc_type=DocType.SPEC,
            embedding=[0.1, 0.2, 0.3, 0.4],
        )
        assert doc.embedding == [0.1, 0.2, 0.3, 0.4]

    def test_document_serialization(self, sample_document: Document) -> None:
        """Test document can be serialized to dict and back."""
        data = sample_document.model_dump()
        assert data["id"] == "doc-001"
        assert data["doc_type"] == "architecture"

        # Reconstruct from dict
        reconstructed = Document.model_validate(data)
        assert reconstructed == sample_document

    def test_document_json_roundtrip(self, sample_document: Document) -> None:
        """Test document JSON serialization roundtrip."""
        json_str = sample_document.model_dump_json()
        reconstructed = Document.model_validate_json(json_str)
        assert reconstructed == sample_document

    def test_all_doc_types(self) -> None:
        """Test all document types are valid."""
        for doc_type in DocType:
            doc = Document(
                id=f"doc-{doc_type.value}",
                title=f"Test {doc_type.value}",
                content="content",
                doc_type=doc_type,
            )
            assert doc.doc_type == doc_type

    def test_invalid_doc_type(self) -> None:
        """Test that invalid doc_type raises validation error."""
        with pytest.raises(ValidationError):
            Document(
                id="bad",
                title="Bad",
                content="content",
                doc_type="invalid",  # type: ignore[arg-type]
            )


class TestApprovalRequest:
    """Tests for the ApprovalRequest model."""

    def test_create_approval_request(self, sample_approval_request: ApprovalRequest) -> None:
        """Test creating an approval request."""
        assert sample_approval_request.source == "kiro-vscode"
        assert sample_approval_request.action_type == "file_create"
        assert sample_approval_request.risk_level == RiskLevel.LOW

    def test_default_risk_level(self) -> None:
        """Test default risk level is LOW."""
        request = ApprovalRequest(
            source="test",
            action_type="read",
            context={},
        )
        assert request.risk_level == RiskLevel.LOW

    def test_all_risk_levels(self) -> None:
        """Test all risk levels are valid."""
        for level in RiskLevel:
            request = ApprovalRequest(
                source="test",
                action_type="action",
                risk_level=level,
            )
            assert request.risk_level == level

    def test_serialization(self, sample_approval_request: ApprovalRequest) -> None:
        """Test approval request serialization."""
        data = sample_approval_request.model_dump()
        reconstructed = ApprovalRequest.model_validate(data)
        assert reconstructed == sample_approval_request


class TestApprovalDecision:
    """Tests for the ApprovalDecision model."""

    def test_approved_decision(self) -> None:
        """Test creating an approved decision."""
        decision = ApprovalDecision(
            approved=True,
            reason="Low risk action",
            confidence=0.95,
            escalated=False,
        )
        assert decision.approved is True
        assert decision.confidence == 0.95
        assert decision.escalated is False

    def test_rejected_decision(self) -> None:
        """Test creating a rejected decision."""
        decision = ApprovalDecision(
            approved=False,
            reason="High risk without context",
            confidence=0.3,
            escalated=True,
        )
        assert decision.approved is False
        assert decision.escalated is True

    def test_confidence_bounds(self) -> None:
        """Test that confidence must be between 0 and 1."""
        with pytest.raises(ValidationError):
            ApprovalDecision(approved=True, confidence=1.5)

        with pytest.raises(ValidationError):
            ApprovalDecision(approved=True, confidence=-0.1)

    def test_confidence_edge_values(self) -> None:
        """Test confidence at boundary values."""
        decision_zero = ApprovalDecision(approved=True, confidence=0.0)
        assert decision_zero.confidence == 0.0

        decision_one = ApprovalDecision(approved=True, confidence=1.0)
        assert decision_one.confidence == 1.0


class TestDriftReport:
    """Tests for the DriftReport model."""

    def test_create_drift_report(self) -> None:
        """Test creating a drift report."""
        report = DriftReport(
            severity="high",
            description="Significant deviation from architecture plan",
            planned_vs_actual={
                "planned": "microservices",
                "actual": "monolith",
            },
            recommendation="Refactor to align with architecture document",
        )
        assert report.severity == "high"
        assert report.planned_vs_actual["planned"] == "microservices"
        assert report.recommendation != ""

    def test_drift_report_defaults(self) -> None:
        """Test drift report with default values."""
        report = DriftReport(
            severity="low",
            description="Minor style deviation",
        )
        assert report.planned_vs_actual == {}
        assert report.recommendation == ""

    def test_drift_report_serialization(self) -> None:
        """Test drift report serialization roundtrip."""
        report = DriftReport(
            severity="medium",
            description="Some drift",
            planned_vs_actual={"a": "b"},
            recommendation="Fix it",
        )
        data = report.model_dump()
        reconstructed = DriftReport.model_validate(data)
        assert reconstructed == report
