"""Configuration loading logic for Kiro Pilot.

Merges default_config.yaml with user overrides and environment variables.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from kiro_pilot.config.settings import Settings

# Default config location relative to the project root
DEFAULT_CONFIG_PATH = Path(__file__).parent.parent.parent.parent / "config" / "default_config.yaml"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Deep merge two dictionaries. Override values take precedence."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_yaml_config(path: Path) -> dict[str, Any]:
    """Load a YAML configuration file."""
    if not path.exists():
        return {}
    with open(path) as f:
        data = yaml.safe_load(f)
    return data if isinstance(data, dict) else {}


def load_settings(
    config_path: Path | None = None,
    user_config_path: Path | None = None,
) -> Settings:
    """Load settings by merging defaults, user overrides, and environment variables.

    Priority (highest to lowest):
    1. Environment variables (KIRO_PILOT_ prefix)
    2. User config file (if provided)
    3. Default config file

    Args:
        config_path: Path to default config. Uses built-in default if None.
        user_config_path: Path to user override config. Skipped if None.

    Returns:
        Fully resolved Settings instance.
    """
    # Load default config
    default_path = config_path or DEFAULT_CONFIG_PATH
    defaults = load_yaml_config(default_path)

    # Load user overrides
    user_overrides: dict[str, Any] = {}
    if user_config_path is not None:
        user_overrides = load_yaml_config(user_config_path)

    # Merge: defaults <- user overrides
    merged = _deep_merge(defaults, user_overrides)

    # Create settings (env vars are applied automatically by pydantic-settings)
    return Settings.from_dict(merged)
