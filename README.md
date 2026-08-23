# Kiro Pilot

A local supervisory agent that monitors and guides the Kiro AI tool running in VS Code, ensuring it stays aligned with your project plans and specifications.

## Feature Highlights

- **Approval Engine** - Rule-based and context-aware decision system that auto-approves safe actions and escalates risky ones for human review
- **Drift Detection** - Continuously compares AI agent output against ingested plan documents using semantic analysis
- **Context Store** - ChromaDB-backed semantic search over your project plans, PRDs, and architecture docs
- **UI Automation** - Monitors VS Code/Kiro permission dialogs and acts on approval decisions automatically
- **Real-time Dashboard** - FastAPI web dashboard with WebSocket-driven live updates, approval history, and escalation management
- **Smart Notifications** - Adaptive notification levels (silent, toast, dashboard, urgent) based on event patterns

## Architecture Overview

```
+-------------------+       +-------------------+       +-------------------+
|   UI Automation   |       |   Context Store   |       | Drift Detector    |
| (Prompt Detector) | ----> |   (ChromaDB +     | <---- | (Semantic + Struct|
| (Action Executor) |       |    Embeddings)    |       |  Strategies)      |
+--------+----------+       +--------+----------+       +--------+----------+
         |                           |                           |
         v                           v                           v
+--------+---------------------------+---------------------------+----------+
|                              Event Bus                                     |
|                    (Async Pub/Sub with History)                             |
+--------+---------------------------+---------------------------+----------+
         |                           |                           |
         v                           v                           v
+--------+----------+       +--------+----------+       +--------+----------+
| Approval Engine   |       |   Orchestrator    |       |    Dashboard      |
| (Rules + Context) |       | (Lifecycle Mgmt)  |       | (FastAPI + WS)    |
| (History + Stats) |       | (Signal Handling) |       | (Notifications)   |
+-------------------+       +-------------------+       +-------------------+
```

## Quick Start

### Installation

```bash
# Clone the repository
git clone https://github.com/your-org/kiro-pilot.git
cd kiro-pilot

# Install in development mode
pip install -e '.[dev]'
```

### Configure

Create a configuration file (optional, defaults are sensible):

```yaml
# config/my_config.yaml
approval:
  auto_approve_threshold: 0.8
  escalation_threshold: 0.4
drift:
  check_interval_seconds: 30
  strictness_level: medium
dashboard:
  port: 8080
```

### Ingest Your Documents

```bash
# Ingest a single document
kiro-pilot ingest docs/architecture.md --type architecture

# Ingest an entire directory
kiro-pilot ingest docs/ --type spec
```

### Run the Agent

```bash
# Start with default config
kiro-pilot start

# Start with custom config and port
kiro-pilot start --config config/my_config.yaml --port 9000
```

Open your browser to `http://127.0.0.1:8080` to view the dashboard.

## CLI Reference

| Command | Description | Example |
|---------|-------------|---------|
| `start` | Launch the full agent | `kiro-pilot start --port 9000` |
| `ingest <path>` | Ingest documents | `kiro-pilot ingest docs/ --type plan` |
| `status` | Show agent status | `kiro-pilot status` |
| `config` | View/edit config | `kiro-pilot config --show` |
| `history` | Show approval history | `kiro-pilot history --last 20` |
| `drift-check` | One-time drift analysis | `kiro-pilot drift-check` |
| `--version` | Show version | `kiro-pilot --version` |

### Command Details

```bash
# Start the agent
kiro-pilot start [--config PATH] [--host HOST] [--port PORT]

# Ingest documents into context store
kiro-pilot ingest <path> [--type {idea,prd,plan,architecture,spec}]

# Check agent status (connects to running agent)
kiro-pilot status

# View or modify configuration
kiro-pilot config --show
kiro-pilot config --set approval.auto_approve_threshold 0.9

# View approval history
kiro-pilot history [--last N]

# Run one-time drift analysis
kiro-pilot drift-check
```

## Configuration Reference

### Approval Engine

| Setting | Type | Default | Description |
|---------|------|---------|-------------|
| `auto_approve_threshold` | float | 0.8 | Confidence above which actions are auto-approved |
| `escalation_threshold` | float | 0.4 | Confidence below which actions are escalated to human |
| `default_trust_level` | float | 0.5 | Trust level when no context is available |
| `max_auto_approvals_per_minute` | int | 10 | Rate limit for auto-approvals |

### Drift Detection

| Setting | Type | Default | Description |
|---------|------|---------|-------------|
| `check_interval_seconds` | int | 30 | How often to check for drift |
| `drift_threshold` | float | 0.3 | Score (0-1) above which drift is reported |
| `strictness_level` | enum | medium | low, medium, high, or adaptive |

### UI Automation

| Setting | Type | Default | Description |
|---------|------|---------|-------------|
| `poll_interval_ms` | int | 500 | How often to poll for UI prompts |
| `window_title_pattern` | str | `.*(?:Kiro\|Visual Studio Code).*` | Regex for window detection |
| `screenshot_on_action` | bool | true | Capture screenshots before/after actions |

### Dashboard

| Setting | Type | Default | Description |
|---------|------|---------|-------------|
| `host` | str | 127.0.0.1 | Dashboard bind address |
| `port` | int | 8080 | Dashboard port |
| `notification_level` | str | info | Minimum notification level |

### Environment Variables

All settings can be overridden via environment variables with the `KIRO_PILOT_` prefix and `__` as nested delimiter:

```bash
export KIRO_PILOT_APPROVAL__AUTO_APPROVE_THRESHOLD=0.9
export KIRO_PILOT_DASHBOARD__PORT=9000
export KIRO_PILOT_DRIFT__CHECK_INTERVAL_SECONDS=60
```

## How It Works

### Approval Flow

1. **Detection** - The UI automation layer polls for permission dialogs in VS Code/Kiro
2. **Request Creation** - Dialog text is analyzed, risk level assessed, and an ApprovalRequest created
3. **Rule Check** - The approval engine first checks configured rules (fast path)
4. **Context Query** - If no rule matches, the context store is queried for relevant plan sections
5. **Decision** - Confidence score is computed; if above threshold, auto-approve; if below, escalate
6. **Execution** - The action executor clicks the appropriate button (Allow/Deny)
7. **Logging** - Decision is recorded in history for audit trail and stats

### Drift Detection

1. **Scheduled Check** - Every N seconds (configurable), the drift detector runs
2. **State Capture** - Current workspace state (file tree, git log) is gathered
3. **Plan Query** - Relevant plan documents are retrieved from the context store
4. **Strategy Scoring** - Multiple strategies (semantic, structural, milestone) compute drift scores
5. **Reporting** - If drift exceeds threshold, a DriftDetectedEvent is published
6. **Notification** - The notification manager determines the appropriate alert level

### Notification Levels

| Level | Trigger | Action |
|-------|---------|--------|
| Silent | Routine auto-approvals | Log only |
| Toast | First drift above threshold | Desktop notification |
| Dashboard | Escalation needed | Open browser to dashboard |
| Urgent | Repeated escalations, high drift | Toast + dashboard + highlight |

## Development Setup

```bash
# Clone and install
git clone https://github.com/your-org/kiro-pilot.git
cd kiro-pilot
pip install -e '.[dev]'

# Run tests
python -m pytest tests/ -v

# Run linter
ruff check src/

# Run type checker
mypy src/

# Run the CLI
python -m kiro_pilot --help
```

## Project Structure

```
kiro-pilot/
├── src/kiro_pilot/
│   ├── __init__.py              # Package version
│   ├── __main__.py              # python -m kiro_pilot entry point
│   ├── cli.py                   # CLI with argparse subcommands
│   ├── orchestrator.py          # Main orchestrator wiring components
│   ├── core/
│   │   ├── event_bus.py         # Async pub/sub event bus
│   │   ├── interfaces.py        # Abstract base classes
│   │   └── models.py            # Shared Pydantic models
│   ├── config/
│   │   ├── settings.py          # Pydantic Settings models
│   │   └── loader.py            # YAML + env config loading
│   ├── context_store/
│   │   ├── store.py             # ChromaDB-backed store
│   │   ├── chunker.py           # Document chunking
│   │   ├── embedder.py          # Sentence-transformer embeddings
│   │   └── watcher.py           # File system watcher
│   ├── approval_engine/
│   │   ├── evaluator.py         # Main decision engine
│   │   ├── rules.py             # Rule definitions and matching
│   │   ├── history.py           # SQLite-backed approval history
│   │   └── escalation.py        # Escalation management
│   ├── drift_detector/
│   │   ├── analyzer.py          # IDriftDetector implementation
│   │   ├── tracker.py           # Progress tracking
│   │   ├── strategies.py        # Detection strategies
│   │   └── reporter.py          # Report formatting and publishing
│   ├── ui_automation/
│   │   ├── base.py              # Abstract backend interface
│   │   ├── detector.py          # Prompt detection
│   │   ├── actions.py           # Action execution
│   │   ├── mock_backend.py      # Mock for testing/Linux
│   │   └── windows_backend.py   # Windows pywinauto backend
│   └── dashboard/
│       ├── app.py               # FastAPI application factory
│       ├── notifier.py          # Notification management
│       ├── websocket_manager.py # WebSocket connections
│       └── templates/           # HTML templates
├── tests/                       # Mirror of src structure
├── docs/
│   ├── ARCHITECTURE.md          # Detailed architecture doc
│   ├── CONFIGURATION.md         # Full config reference
│   └── SETUP_WINDOWS.md         # Windows setup guide
├── config/
│   └── default_config.yaml      # Default configuration
├── pyproject.toml               # Package metadata and dependencies
└── README.md                    # This file
```

## License

MIT
