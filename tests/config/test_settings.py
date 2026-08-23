"""Tests for configuration settings and loading."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import pytest
import yaml

from kiro_pilot.config.loader import load_settings, load_yaml_config, _deep_merge
from kiro_pilot.config.settings import (
    ApprovalConfig,
    ContextStoreConfig,
    DashboardConfig,
    DriftConfig,
    Settings,
    StrictnessLevel,
    UIConfig,
)


class TestSettings:
    """Tests for the Settings model."""

    def test_default_settings(self, sample_config: Settings) -> None:
        """Test that default settings are created with expected values."""
        assert sample_config.context_store.embedding_model == "all-MiniLM-L6-v2"
        assert sample_config.context_store.chunk_size == 512
        assert sample_config.approval.auto_approve_threshold == 0.8
        assert sample_config.drift.strictness_level == StrictnessLevel.MEDIUM
        assert sample_config.ui.poll_interval_ms == 500
        assert sample_config.dashboard.host == "127.0.0.1"
        assert sample_config.dashboard.port == 8080

    def test_context_store_config(self) -> None:
        """Test ContextStoreConfig defaults and construction."""
        config = ContextStoreConfig()
        assert config.embedding_model == "all-MiniLM-L6-v2"
        assert config.chunk_size == 512
        assert config.similarity_threshold == 0.7

    def test_approval_config(self) -> None:
        """Test ApprovalConfig defaults and construction."""
        config = ApprovalConfig()
        assert config.auto_approve_threshold == 0.8
        assert config.escalation_threshold == 0.4
        assert config.default_trust_level == 0.5
        assert config.max_auto_approvals_per_minute == 10

    def test_drift_config(self) -> None:
        """Test DriftConfig defaults and construction."""
        config = DriftConfig()
        assert config.check_interval_seconds == 30
        assert config.drift_threshold == 0.3
        assert config.strictness_level == StrictnessLevel.MEDIUM

    def test_ui_config(self) -> None:
        """Test UIConfig defaults and construction."""
        config = UIConfig()
        assert config.poll_interval_ms == 500
        assert "Kiro" in config.window_title_pattern
        assert "Visual Studio Code" in config.window_title_pattern
        assert config.screenshot_on_action is True

    def test_dashboard_config(self) -> None:
        """Test DashboardConfig defaults and construction."""
        config = DashboardConfig()
        assert config.host == "127.0.0.1"
        assert config.port == 8080
        assert config.notification_level == "info"

    def test_strictness_levels(self) -> None:
        """Test all strictness levels are valid."""
        for level in StrictnessLevel:
            config = DriftConfig(strictness_level=level)
            assert config.strictness_level == level

    def test_settings_from_dict(self) -> None:
        """Test creating settings from a dictionary."""
        data = {
            "context_store": {"chunk_size": 1024},
            "approval": {"auto_approve_threshold": 0.9},
            "dashboard": {"port": 9090},
        }
        settings = Settings.from_dict(data)
        assert settings.context_store.chunk_size == 1024
        assert settings.approval.auto_approve_threshold == 0.9
        assert settings.dashboard.port == 9090
        # Defaults for unspecified values
        assert settings.drift.strictness_level == StrictnessLevel.MEDIUM


class TestConfigLoading:
    """Tests for config file loading."""

    def test_load_yaml_config(self, tmp_path: Path) -> None:
        """Test loading a YAML config file."""
        config_file = tmp_path / "test_config.yaml"
        config_data = {
            "context_store": {"chunk_size": 256},
            "dashboard": {"port": 3000},
        }
        config_file.write_text(yaml.dump(config_data))

        result = load_yaml_config(config_file)
        assert result["context_store"]["chunk_size"] == 256
        assert result["dashboard"]["port"] == 3000

    def test_load_nonexistent_yaml(self, tmp_path: Path) -> None:
        """Test loading a non-existent file returns empty dict."""
        result = load_yaml_config(tmp_path / "does_not_exist.yaml")
        assert result == {}

    def test_deep_merge(self) -> None:
        """Test deep merging of configuration dicts."""
        base = {
            "context_store": {"chunk_size": 512, "similarity_threshold": 0.7},
            "dashboard": {"host": "localhost", "port": 8080},
        }
        override = {
            "context_store": {"chunk_size": 1024},
            "dashboard": {"port": 9090},
        }
        result = _deep_merge(base, override)
        assert result["context_store"]["chunk_size"] == 1024
        assert result["context_store"]["similarity_threshold"] == 0.7
        assert result["dashboard"]["host"] == "localhost"
        assert result["dashboard"]["port"] == 9090

    def test_load_settings_from_yaml(self, tmp_path: Path) -> None:
        """Test loading full settings from a YAML file."""
        config_file = tmp_path / "config.yaml"
        config_data = {
            "context_store": {
                "embedding_model": "custom-model",
                "chunk_size": 1024,
                "similarity_threshold": 0.8,
            },
            "approval": {
                "auto_approve_threshold": 0.9,
                "escalation_threshold": 0.3,
                "default_trust_level": 0.6,
                "max_auto_approvals_per_minute": 20,
            },
            "drift": {
                "check_interval_seconds": 60,
                "drift_threshold": 0.5,
                "strictness_level": "high",
            },
            "ui": {
                "poll_interval_ms": 1000,
                "window_title_pattern": ".*Test.*",
                "screenshot_on_action": False,
            },
            "dashboard": {
                "host": "0.0.0.0",
                "port": 9090,
                "notification_level": "warning",
            },
        }
        config_file.write_text(yaml.dump(config_data))

        settings = load_settings(config_path=config_file)
        assert settings.context_store.embedding_model == "custom-model"
        assert settings.context_store.chunk_size == 1024
        assert settings.approval.auto_approve_threshold == 0.9
        assert settings.drift.strictness_level == StrictnessLevel.HIGH
        assert settings.ui.poll_interval_ms == 1000
        assert settings.dashboard.port == 9090

    def test_load_settings_with_user_overrides(self, tmp_path: Path) -> None:
        """Test that user overrides take precedence over defaults."""
        default_file = tmp_path / "default.yaml"
        default_data = {
            "context_store": {"chunk_size": 512},
            "dashboard": {"port": 8080},
        }
        default_file.write_text(yaml.dump(default_data))

        user_file = tmp_path / "user.yaml"
        user_data = {
            "dashboard": {"port": 3000},
        }
        user_file.write_text(yaml.dump(user_data))

        settings = load_settings(config_path=default_file, user_config_path=user_file)
        assert settings.context_store.chunk_size == 512  # from default
        assert settings.dashboard.port == 3000  # from user override

    def test_env_var_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that environment variables override config values."""
        monkeypatch.setenv("KIRO_PILOT_DASHBOARD__PORT", "5555")
        settings = Settings()
        assert settings.dashboard.port == 5555

    def test_load_default_config_yaml(self) -> None:
        """Test loading the default config file that ships with the project."""
        default_config = Path(__file__).parent.parent.parent / "config" / "default_config.yaml"
        if default_config.exists():
            settings = load_settings(config_path=default_config)
            assert settings.context_store.embedding_model == "all-MiniLM-L6-v2"
            assert settings.approval.max_auto_approvals_per_minute == 10
            assert settings.drift.check_interval_seconds == 30
            assert settings.dashboard.host == "127.0.0.1"
