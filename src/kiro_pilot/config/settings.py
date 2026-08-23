"""Pydantic Settings models for Kiro Pilot configuration."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class StrictnessLevel(StrEnum):
    """Drift detection strictness level."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    ADAPTIVE = "adaptive"


class ContextStoreConfig(BaseModel):
    """Configuration for the context/knowledge store."""

    embedding_model: str = "all-MiniLM-L6-v2"
    chunk_size: int = 512
    similarity_threshold: float = 0.7


class ApprovalConfig(BaseModel):
    """Configuration for the approval engine."""

    auto_approve_threshold: float = 0.8
    escalation_threshold: float = 0.4
    default_trust_level: float = 0.5
    max_auto_approvals_per_minute: int = 10


class DriftConfig(BaseModel):
    """Configuration for drift detection."""

    check_interval_seconds: int = 30
    drift_threshold: float = 0.3
    strictness_level: StrictnessLevel = StrictnessLevel.MEDIUM


class UIConfig(BaseModel):
    """Configuration for UI automation."""

    poll_interval_ms: int = 500
    window_title_pattern: str = ".*(?:Kiro|Visual Studio Code).*"
    screenshot_on_action: bool = True


class DashboardConfig(BaseModel):
    """Configuration for the monitoring dashboard."""

    host: str = "127.0.0.1"
    port: int = 8080
    notification_level: str = "info"


class Settings(BaseSettings):
    """Main settings for Kiro Pilot, loaded from YAML + env vars."""

    model_config = SettingsConfigDict(
        env_prefix="KIRO_PILOT_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    context_store: ContextStoreConfig = Field(default_factory=ContextStoreConfig)
    approval: ApprovalConfig = Field(default_factory=ApprovalConfig)
    drift: DriftConfig = Field(default_factory=DriftConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    dashboard: DashboardConfig = Field(default_factory=DashboardConfig)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        """Create settings from a dictionary (e.g., parsed YAML)."""
        return cls(**data)
