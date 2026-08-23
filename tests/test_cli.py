"""Tests for the CLI entry point."""

from __future__ import annotations

import subprocess
import sys

import pytest

from kiro_pilot.cli import create_parser


class TestCLIParser:
    """Tests for the argument parser configuration."""

    def test_version_flag(self) -> None:
        """--version flag shows version and exits."""
        result = subprocess.run(
            [sys.executable, "-m", "kiro_pilot", "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert "0.1.0" in result.stdout

    def test_help_shows_commands(self) -> None:
        """--help shows available commands."""
        result = subprocess.run(
            [sys.executable, "-m", "kiro_pilot", "--help"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert "start" in result.stdout
        assert "ingest" in result.stdout
        assert "status" in result.stdout
        assert "config" in result.stdout
        assert "history" in result.stdout
        assert "drift-check" in result.stdout

    def test_no_command_shows_help(self) -> None:
        """Running with no command shows help and exits cleanly."""
        result = subprocess.run(
            [sys.executable, "-m", "kiro_pilot"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert "usage" in result.stdout.lower() or "kiro-pilot" in result.stdout.lower()

    def test_start_help(self) -> None:
        """start --help shows start command options."""
        result = subprocess.run(
            [sys.executable, "-m", "kiro_pilot", "start", "--help"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert "--config" in result.stdout
        assert "--host" in result.stdout
        assert "--port" in result.stdout

    def test_ingest_help(self) -> None:
        """ingest --help shows ingest command options."""
        result = subprocess.run(
            [sys.executable, "-m", "kiro_pilot", "ingest", "--help"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert "path" in result.stdout
        assert "--type" in result.stdout


class TestParserParsing:
    """Tests for argument parser parsing logic."""

    def test_parser_creates_successfully(self) -> None:
        """Parser is created without errors."""
        parser = create_parser()
        assert parser is not None

    def test_parse_start_command(self) -> None:
        """Parses start command with options."""
        parser = create_parser()
        args = parser.parse_args(["start", "--host", "0.0.0.0", "--port", "9000"])
        assert args.command == "start"
        assert args.host == "0.0.0.0"
        assert args.port == 9000

    def test_parse_ingest_command(self) -> None:
        """Parses ingest command with path and type."""
        parser = create_parser()
        args = parser.parse_args(["ingest", "/path/to/doc.md", "--type", "plan"])
        assert args.command == "ingest"
        assert args.path == "/path/to/doc.md"
        assert args.type == "plan"

    def test_parse_config_show(self) -> None:
        """Parses config --show."""
        parser = create_parser()
        args = parser.parse_args(["config", "--show"])
        assert args.command == "config"
        assert args.show is True

    def test_parse_config_set(self) -> None:
        """Parses config --set KEY VALUE."""
        parser = create_parser()
        args = parser.parse_args(["config", "--set", "approval.threshold", "0.9"])
        assert args.command == "config"
        assert args.set == ["approval.threshold", "0.9"]

    def test_parse_history_last(self) -> None:
        """Parses history --last N."""
        parser = create_parser()
        args = parser.parse_args(["history", "--last", "20"])
        assert args.command == "history"
        assert args.last == 20

    def test_parse_drift_check(self) -> None:
        """Parses drift-check command."""
        parser = create_parser()
        args = parser.parse_args(["drift-check"])
        assert args.command == "drift-check"


class TestCLICommands:
    """Tests for CLI command execution."""

    def test_config_show_command(self) -> None:
        """config command without args shows configuration."""
        result = subprocess.run(
            [sys.executable, "-m", "kiro_pilot", "config", "--show"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert "context_store" in result.stdout
        assert "approval" in result.stdout

    def test_ingest_nonexistent_path(self) -> None:
        """ingest with nonexistent path exits with error."""
        result = subprocess.run(
            [sys.executable, "-m", "kiro_pilot", "ingest", "/nonexistent/path.md"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode != 0
        assert "Error" in result.stderr or "error" in result.stderr.lower()

    def test_status_no_agent_running(self) -> None:
        """status command fails gracefully when no agent is running."""
        result = subprocess.run(
            [sys.executable, "-m", "kiro_pilot", "status"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        # Should fail but not crash
        assert result.returncode != 0
        assert "connect" in result.stdout.lower() or "error" in result.stdout.lower()
