"""Shared Pydantic models for Kiro Pilot."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class DocType(StrEnum):
    """Document type classification."""

    IDEA = "idea"
    PRD = "prd"
    PLAN = "plan"
    ARCHITECTURE = "architecture"
    SPEC = "spec"


class RiskLevel(StrEnum):
    """Risk level classification for actions."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Document(BaseModel):
    """A document ingested into the context store."""

    id: str
    title: str
    content: str
    doc_type: DocType
    metadata: dict[str, Any] = Field(default_factory=dict)
    embedding: list[float] | None = None


class ApprovalRequest(BaseModel):
    """A request for approval of an action."""

    source: str
    action_type: str
    context: dict[str, Any] = Field(default_factory=dict)
    risk_level: RiskLevel = RiskLevel.LOW


class ApprovalDecision(BaseModel):
    """The decision on an approval request."""

    approved: bool
    reason: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    escalated: bool = False


class DriftReport(BaseModel):
    """Report of drift between planned and actual behavior."""

    severity: str
    description: str
    planned_vs_actual: dict[str, Any] = Field(default_factory=dict)
    recommendation: str = ""
