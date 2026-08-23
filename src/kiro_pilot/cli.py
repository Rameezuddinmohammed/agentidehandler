"""CLI entry point for Kiro Pilot."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import kiro_pilot


def create_parser() -> argparse.ArgumentParser:
    """Create the argument parser with all subcommands."""
    parser = argparse.ArgumentParser(
        prog="kiro-pilot",
        description="Kiro Pilot - A local supervisory agent for Kiro AI in VS Code",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"kiro-pilot {kiro_pilot.__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # start command
    start_parser = subparsers.add_parser("start", help="Launch the full Kiro Pilot agent")
    start_parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to configuration YAML file",
    )
    start_parser.add_argument(
        "--host",
        type=str,
        default=None,
        help="Dashboard host (default: 127.0.0.1)",
    )
    start_parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Dashboard port (default: 8080)",
    )

    # ingest command
    ingest_parser = subparsers.add_parser(
        "ingest", help="Ingest a document or directory into the context store"
    )
    ingest_parser.add_argument("path", type=str, help="Path to file or directory to ingest")
    ingest_parser.add_argument(
        "--type",
        type=str,
        choices=["idea", "prd", "plan", "architecture", "spec"],
        default="spec",
        help="Document type classification (default: spec)",
    )

    # status command
    subparsers.add_parser("status", help="Show current agent status")

    # config command
    config_parser = subparsers.add_parser("config", help="View or edit configuration")
    config_group = config_parser.add_mutually_exclusive_group()
    config_group.add_argument(
        "--show",
        action="store_true",
        help="Show current configuration",
    )
    config_group.add_argument(
        "--set",
        nargs=2,
        metavar=("KEY", "VALUE"),
        help="Set a configuration value (e.g., approval.auto_approve_threshold 0.9)",
    )

    # history command
    history_parser = subparsers.add_parser("history", help="Show recent approval history")
    history_parser.add_argument(
        "--last",
        type=int,
        default=10,
        help="Number of recent entries to show (default: 10)",
    )

    # drift-check command
    subparsers.add_parser("drift-check", help="Run a one-time drift analysis and print report")

    return parser


def _load_config(config_path: str | None = None) -> Any:
    """Load settings from config file or defaults."""
    from kiro_pilot.config.loader import load_settings

    user_path = Path(config_path) if config_path else None
    return load_settings(user_config_path=user_path)


def cmd_start(args: argparse.Namespace) -> None:
    """Launch the full Kiro Pilot agent."""
    config = _load_config(args.config)

    if args.host:
        config.dashboard.host = args.host
    if args.port:
        config.dashboard.port = args.port

    from kiro_pilot.orchestrator import Orchestrator

    orchestrator = Orchestrator(config)

    print(f"Starting Kiro Pilot v{kiro_pilot.__version__}...")
    print(f"Dashboard: http://{config.dashboard.host}:{config.dashboard.port}")

    try:
        asyncio.run(_run_agent(orchestrator, config))
    except KeyboardInterrupt:
        print("\nShutdown complete.")


async def _run_agent(orchestrator: Any, config: Any) -> None:
    """Run the agent with uvicorn serving the dashboard."""
    import uvicorn

    uvi_config = uvicorn.Config(
        orchestrator.dashboard_app,
        host=config.dashboard.host,
        port=config.dashboard.port,
        log_level="info",
    )
    server = uvicorn.Server(uvi_config)

    await orchestrator.start()
    try:
        await server.serve()
    finally:
        await orchestrator.stop()


def cmd_ingest(args: argparse.Namespace) -> None:
    """Ingest a document or directory into the context store."""
    config = _load_config(None)
    path = Path(args.path)

    if not path.exists():
        print(f"Error: Path does not exist: {path}", file=sys.stderr)
        sys.exit(1)

    from kiro_pilot.context_store import ContextStore
    from kiro_pilot.core.models import DocType

    store = ContextStore(config=config.context_store)
    doc_type = DocType(args.type)

    async def _do_ingest() -> None:
        if path.is_dir():
            doc_ids = await store.ingest_directory(path, doc_type=doc_type)
            print(f"Ingested {len(doc_ids)} document(s) from {path}")
        else:
            doc_id = await store.ingest_document(path=path, doc_type=doc_type)
            print(f"Ingested document: {path} (id: {doc_id})")

    asyncio.run(_do_ingest())


def cmd_status(args: argparse.Namespace) -> None:
    """Show current agent status."""
    import httpx

    config = _load_config(None)
    url = f"http://{config.dashboard.host}:{config.dashboard.port}/api/status"

    try:
        response = httpx.get(url, timeout=5.0)
        if response.status_code == 200:
            data = response.json()
            print("Kiro Pilot Status")
            print("=" * 40)
            print(f"  Running: {data.get('running', False)}")
            uptime = data.get("uptime_seconds", 0)
            print(f"  Uptime: {uptime:.0f}s")
            components = data.get("components", {})
            print("  Components:")
            for name, status in components.items():
                print(f"    {name}: {status}")
            stats = data.get("approval_stats", {})
            print(f"  Approvals: {stats.get('total_approved', 0)}")
            print(f"  Denied: {stats.get('total_denied', 0)}")
            print(f"  Escalated: {stats.get('total_escalated', 0)}")
        else:
            print(f"Error: Dashboard returned status {response.status_code}")
            sys.exit(1)
    except httpx.ConnectError:
        print("Error: Cannot connect to Kiro Pilot agent.")
        print(f"Is the agent running? (Expected at {url})")
        sys.exit(1)


def cmd_config(args: argparse.Namespace) -> None:
    """View or edit configuration."""
    config = _load_config(None)

    if args.set:
        key, value = args.set
        parts = key.split(".")
        obj: Any = config
        for part in parts[:-1]:
            obj = getattr(obj, part, None)
            if obj is None:
                print(f"Error: Unknown config path: {key}", file=sys.stderr)
                sys.exit(1)
        field_name = parts[-1]
        if not hasattr(obj, field_name):
            print(f"Error: Unknown config key: {key}", file=sys.stderr)
            sys.exit(1)

        # Convert value to appropriate type
        current = getattr(obj, field_name)
        if isinstance(current, float):
            typed_value: Any = float(value)
        elif isinstance(current, int):
            typed_value = int(value)
        elif isinstance(current, bool):
            typed_value = value.lower() in ("true", "1", "yes")
        else:
            typed_value = value

        object.__setattr__(obj, field_name, typed_value)
        print(f"Set {key} = {typed_value}")
    else:
        # Show config (--show is the default behavior)
        print("Kiro Pilot Configuration")
        print("=" * 40)
        config_dict = config.model_dump()
        print(json.dumps(config_dict, indent=2, default=str))


def cmd_history(args: argparse.Namespace) -> None:
    """Show recent approval history."""
    import httpx

    config = _load_config(None)
    url = f"http://{config.dashboard.host}:{config.dashboard.port}/api/decisions"

    try:
        response = httpx.get(url, params={"limit": args.last}, timeout=5.0)
        if response.status_code == 200:
            data = response.json()
            decisions = data.get("decisions", [])
            if not decisions:
                print("No approval history found.")
                return
            print(f"Last {len(decisions)} approval decisions:")
            print("-" * 60)
            for d in decisions:
                status = "APPROVED" if d["approved"] else "DENIED"
                if d.get("escalated"):
                    status = "ESCALATED"
                print(
                    f"  [{status}] {d['action_type']} "
                    f"(risk: {d['risk_level']}, confidence: {d['confidence']:.2f})"
                )
                print(f"    Reason: {d['reason']}")
                print()
        else:
            print(f"Error: Dashboard returned status {response.status_code}")
            sys.exit(1)
    except httpx.ConnectError:
        print("Error: Cannot connect to Kiro Pilot agent.")
        print("Is the agent running? Use 'kiro-pilot start' to launch it.")
        sys.exit(1)


def cmd_drift_check(args: argparse.Namespace) -> None:
    """Run a one-time drift analysis and print report."""
    config = _load_config(None)

    from kiro_pilot.context_store import ContextStore
    from kiro_pilot.context_store.embedder import Embedder
    from kiro_pilot.drift_detector import DriftAnalyzer

    store = ContextStore(config=config.context_store)
    embedder = Embedder(model_name=config.context_store.embedding_model)
    analyzer = DriftAnalyzer(
        context_store=store,
        embedder=embedder,
        config=config.drift,
    )

    async def _do_check() -> None:
        print("Running drift analysis...")
        reports = await analyzer.compare_to_plan()
        if not reports:
            print("No drift detected. Everything is aligned with the plan.")
            return
        print(f"\nDrift Analysis Results ({len(reports)} report(s)):")
        print("=" * 60)
        for i, report in enumerate(reports, 1):
            print(f"\n[{i}] Severity: {report.severity.upper()}")
            print(f"    {report.description}")
            print(f"    Recommendation: {report.recommendation}")

    asyncio.run(_do_check())


def main() -> None:
    """Main entry point for the kiro-pilot CLI."""
    parser = create_parser()
    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(0)

    commands = {
        "start": cmd_start,
        "ingest": cmd_ingest,
        "status": cmd_status,
        "config": cmd_config,
        "history": cmd_history,
        "drift-check": cmd_drift_check,
    }

    handler = commands.get(args.command)
    if handler:
        handler(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
