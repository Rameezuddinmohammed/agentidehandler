"""Main orchestrator that wires all Kiro Pilot components together."""

from __future__ import annotations

import asyncio
import logging
import signal
import time
from typing import Any

from kiro_pilot.approval_engine import ApprovalEngine, ApprovalHistory, EscalationManager
from kiro_pilot.config.settings import Settings
from kiro_pilot.context_store import ContextStore
from kiro_pilot.context_store.embedder import Embedder
from kiro_pilot.core.event_bus import (
    ApprovalRequestEvent,
    BaseEvent,
    DriftDetectedEvent,
    EscalationEvent,
    EventBus,
    EventType,
)
from kiro_pilot.core.models import ApprovalRequest, RiskLevel
from kiro_pilot.dashboard import NotificationManager, WebSocketManager, create_app
from kiro_pilot.dashboard.app import DashboardDependencies
from kiro_pilot.drift_detector import DriftAnalyzer, DriftReporter
from kiro_pilot.ui_automation import ActionExecutor, MockBackend, PromptDetector

logger = logging.getLogger(__name__)


class Orchestrator:
    """Wires all Kiro Pilot components together and manages the agent lifecycle.

    Responsibilities:
    - Creates and configures all component instances via dependency injection
    - Starts/stops components in the correct order
    - Routes events between components (approval requests, drift, escalation)
    - Manages background tasks (UI polling, drift checks, file watching)
    - Handles graceful shutdown on SIGINT/SIGTERM
    """

    def __init__(self, config: Settings) -> None:
        """Initialize the orchestrator with configuration.

        Args:
            config: Fully resolved Settings instance.
        """
        self._config = config
        self._start_time: float | None = None
        self._running = False
        self._paused = False
        self._tasks: list[asyncio.Task[Any]] = []
        self._shutdown_event = asyncio.Event()

        # Core infrastructure
        self._event_bus = EventBus()

        # Context store
        self._context_store = ContextStore(config=config.context_store)

        # Approval engine components
        self._approval_history = ApprovalHistory()
        self._escalation_manager = EscalationManager(self._event_bus)
        self._approval_engine = ApprovalEngine(
            config=config.approval,
            context_store=self._context_store,
            event_bus=self._event_bus,
            history=self._approval_history,
            escalation_manager=self._escalation_manager,
        )

        # UI automation (uses mock backend on non-Windows)
        self._ui_backend = MockBackend()
        self._prompt_detector = PromptDetector(
            backend=self._ui_backend,
            config=config.ui,
            event_bus=self._event_bus,
        )
        self._action_executor = ActionExecutor(
            backend=self._ui_backend,
            config=config.ui,
        )

        # Drift detector
        self._embedder = Embedder(model_name=config.context_store.embedding_model)
        self._drift_analyzer = DriftAnalyzer(
            context_store=self._context_store,
            embedder=self._embedder,
            config=config.drift,
        )
        self._drift_reporter = DriftReporter(
            event_bus=self._event_bus,
            config=config.drift,
        )

        # Dashboard / Notification
        self._notifier = NotificationManager()
        self._ws_manager = WebSocketManager(self._event_bus)

        # Dashboard FastAPI app
        self._dashboard_deps = DashboardDependencies(
            event_bus=self._event_bus,
            approval_history=self._approval_history,
            escalation_manager=self._escalation_manager,
            settings=self._config,
        )
        self._dashboard_app = create_app(self._dashboard_deps)

    # ---- Properties ----

    @property
    def is_running(self) -> bool:
        """Whether the orchestrator is currently running."""
        return self._running

    @property
    def is_paused(self) -> bool:
        """Whether the orchestrator is currently paused."""
        return self._paused

    @property
    def uptime(self) -> float:
        """Uptime in seconds since start, or 0 if not running."""
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    @property
    def event_bus(self) -> EventBus:
        """Access the event bus."""
        return self._event_bus

    @property
    def approval_engine(self) -> ApprovalEngine:
        """Access the approval engine."""
        return self._approval_engine

    @property
    def context_store(self) -> ContextStore:
        """Access the context store."""
        return self._context_store

    @property
    def drift_analyzer(self) -> DriftAnalyzer:
        """Access the drift analyzer."""
        return self._drift_analyzer

    @property
    def notifier(self) -> NotificationManager:
        """Access the notification manager."""
        return self._notifier

    @property
    def dashboard_app(self):  # noqa: ANN201
        """Access the FastAPI dashboard app."""
        return self._dashboard_app

    @property
    def config(self) -> Settings:
        """Access the current settings."""
        return self._config

    async def stats(self) -> dict[str, Any]:
        """Get statistics from all components.

        Returns:
            Dictionary with counts and stats from each component.
        """
        approval_stats = self._approval_history.get_stats()
        action_stats = await self._action_executor.get_execution_stats()

        return {
            "uptime_seconds": self.uptime,
            "is_running": self._running,
            "is_paused": self._paused,
            "events_processed": len(self._event_bus.history),
            "approval": {
                "total_approved": approval_stats.total_approved,
                "total_denied": approval_stats.total_denied,
                "total_escalated": approval_stats.total_escalated,
                "approvals_per_minute": approval_stats.approvals_per_minute,
            },
            "actions": action_stats,
            "notifications": len(self._notifier.notifications),
            "pending_escalations": len(self._notifier.pending_escalations),
        }

    # ---- Lifecycle ----

    async def start(self) -> None:
        """Initialize and start all components in order.

        Start order:
        1. Event bus
        2. Approval history (DB init)
        3. Event subscriptions
        4. Background tasks (prompt watcher, drift timer)
        """
        if self._running:
            return

        logger.info("Starting Kiro Pilot orchestrator...")
        self._start_time = time.time()
        self._running = True

        # 1. Start event bus
        await self._event_bus.start()

        # 2. Initialize approval history
        await self._approval_history.initialize()

        # 3. Subscribe to events
        self._subscribe_to_events()

        # 4. Start background tasks
        self._tasks.append(asyncio.create_task(self._drift_check_loop()))

        logger.info("Kiro Pilot orchestrator started successfully.")

    async def stop(self) -> None:
        """Gracefully shut down all components.

        Cancels background tasks, stops the event bus, and closes connections.
        """
        if not self._running:
            return

        logger.info("Stopping Kiro Pilot orchestrator...")
        self._running = False
        self._shutdown_event.set()

        # Cancel background tasks
        for task in self._tasks:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._tasks.clear()

        # Stop prompt detector
        await self._prompt_detector.stop()

        # Stop event bus
        await self._event_bus.stop()

        # Close approval history DB
        await self._approval_history.close()

        logger.info("Kiro Pilot orchestrator stopped.")

    def pause(self) -> None:
        """Temporarily pause UI automation and auto-approval."""
        self._paused = True
        logger.info("Orchestrator paused.")

    def resume(self) -> None:
        """Resume UI automation and auto-approval."""
        self._paused = False
        logger.info("Orchestrator resumed.")

    def setup_signal_handlers(self) -> None:
        """Register SIGINT/SIGTERM handlers for graceful shutdown."""
        loop = asyncio.get_event_loop()

        def _handle_signal(sig: signal.Signals) -> None:
            logger.info("Received signal %s, initiating shutdown...", sig.name)
            self._shutdown_event.set()

        try:
            loop.add_signal_handler(signal.SIGINT, _handle_signal, signal.SIGINT)
            loop.add_signal_handler(signal.SIGTERM, _handle_signal, signal.SIGTERM)
        except NotImplementedError:
            # Windows doesn't support add_signal_handler
            pass

    async def run_until_shutdown(self) -> None:
        """Run the orchestrator until a shutdown signal is received."""
        self.setup_signal_handlers()
        await self.start()
        await self._shutdown_event.wait()
        await self.stop()

    # ---- Event Routing ----

    def _subscribe_to_events(self) -> None:
        """Subscribe to events and route them to appropriate handlers."""
        self._event_bus.subscribe(EventType.APPROVAL_REQUEST, self._handle_approval_request)
        self._event_bus.subscribe(EventType.DRIFT_DETECTED, self._handle_drift_detected)
        self._event_bus.subscribe(EventType.ESCALATION, self._handle_escalation)

    async def _handle_approval_request(self, event: BaseEvent) -> None:
        """Handle an approval request event.

        Routes to the approval engine and executes the resulting action.
        """
        if self._paused:
            logger.info("Orchestrator paused, skipping approval request.")
            return

        if not isinstance(event, ApprovalRequestEvent):
            return

        request = ApprovalRequest(
            source=event.source,
            action_type=event.action_type,
            context=event.context,
            risk_level=RiskLevel(event.risk_level),
        )

        decision = await self._approval_engine.evaluate(request)

        await self._notifier.notify(
            f"Approval decision: {decision.reason}",
            level="info" if decision.approved else "warning",
        )

    async def _handle_drift_detected(self, event: BaseEvent) -> None:
        """Handle a drift detected event by notifying the user."""
        if not isinstance(event, DriftDetectedEvent):
            return

        drift_score = event.metadata.get("drift_score", 0.0)
        self._notifier.record_drift_score(drift_score)

        await self._notifier.notify(
            f"Drift detected ({event.severity}): {event.description}",
            level="warning",
        )

    async def _handle_escalation(self, event: BaseEvent) -> None:
        """Handle an escalation event by notifying through the dashboard."""
        if not isinstance(event, EscalationEvent):
            return

        await self._notifier.escalate_to_human(
            reason=event.reason,
            context=event.context,
        )

    # ---- Background Tasks ----

    async def _drift_check_loop(self) -> None:
        """Periodically run drift checks based on configured interval."""
        interval = self._config.drift.check_interval_seconds
        while self._running:
            try:
                await asyncio.sleep(interval)
                if self._paused:
                    continue
                report = await self._drift_analyzer.check_alignment()
                if report is not None:
                    await self._drift_reporter.report(report)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Error in drift check loop")
