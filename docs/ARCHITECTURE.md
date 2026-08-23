# Architecture

This document provides a detailed overview of Kiro Pilot's architecture, component interactions, and data flows.

## Component Diagram

```
+-------------------------------------------------------------------+
|                         Orchestrator                                |
|  (Lifecycle management, signal handling, component wiring)         |
+---+------------------+------------------+------------------+------+
    |                  |                  |                  |
    v                  v                  v                  v
+--------+    +--------+--------+    +--------+    +--------+--------+
| Event  |    | Context Store   |    | Approv |    | Dashboard       |
| Bus    |    |                 |    | Engine |    |                 |
|--------|    |-----------------|    |--------|    |-----------------|
| Pub/Sub|    | ChromaDB        |    | Rules  |    | FastAPI App     |
| Queue  |    | Embedder        |    | Context|    | WebSocket Mgr   |
| History|    | Chunker         |    | History|    | Notifier        |
+--------+    | Watcher         |    | Escal. |    | Templates       |
              +-----------------+    +--------+    +-----------------+
    |                  |                  |                  |
    v                  v                  v                  v
+--------+--------+    +--------+--------+
| UI Automation   |    | Drift Detector  |
|-----------------|    |-----------------|
| Prompt Detector |    | Analyzer        |
| Action Executor |    | Progress Track  |
| Backend (Abs.)  |    | Strategies      |
| Mock / Windows  |    | Reporter        |
+-----------------+    +-----------------+
```

## Data Flows

### Document Ingestion

```
User Document (MD/YAML/TXT)
       |
       v
  [CLI: ingest]
       |
       v
  DocumentChunker  ------>  Chunks (512 tokens each)
       |
       v
  Embedder  ------>  Vector embeddings (sentence-transformers)
       |
       v
  ChromaDB Collection  ------>  Persistent storage with cosine similarity index
```

The ingestion pipeline:
1. User provides a file or directory path via CLI
2. The chunker splits documents by format (markdown headings, paragraphs, YAML keys)
3. Each chunk is embedded using a sentence-transformers model (default: all-MiniLM-L6-v2)
4. Chunks are stored in ChromaDB with metadata (doc_type, source, section)
5. The file watcher can automatically re-ingest changed files

### Decision Flow

```
VS Code/Kiro Window
       |
       v
  PromptDetector (polls every 500ms)
       |  Detects permission dialog
       v
  Risk Assessment  ------>  Keywords -> RiskLevel (low/medium/high/critical)
       |
       v
  ApprovalRequestEvent  ------>  Published to Event Bus
       |
       v
  ApprovalEngine.evaluate()
       |
       +---> Step 1: Rate limit check
       |
       +---> Step 2: Rule-based fast path (pattern matching)
       |           |
       |           +---> Match found -> immediate decision
       |
       +---> Step 3: Context-aware evaluation
       |           |
       |           +---> Query context store for relevant docs
       |           +---> Score alignment (semantic similarity)
       |           +---> Apply thresholds
       |
       v
  ApprovalDecision (approved/denied/escalated)
       |
       v
  ActionExecutor
       |
       +---> Approved -> Click "Allow" button
       +---> Denied -> Click "Deny" button
       +---> Escalated -> Wait for human (dashboard notification)
```

### Drift Detection Flow

```
Timer (every N seconds)
       |
       v
  DriftAnalyzer.check_alignment()
       |
       +---> Get current workspace state (file tree, git log)
       |
       +---> Query context store for plan documents
       |
       +---> Apply detection strategies:
       |         - SemanticDriftStrategy (embedding similarity)
       |         - StructuralDriftStrategy (file tree comparison)
       |         - MilestoneDriftStrategy (checklist progress)
       |         - AdaptiveDriftStrategy (learns from patterns)
       |
       v
  Weighted score (0-100)
       |
       +---> Below threshold -> No action
       |
       +---> Above threshold:
                 |
                 v
           DriftReporter.report()
                 |
                 v
           DriftDetectedEvent -> Event Bus -> NotificationManager
                                                    |
                                                    v
                                              Notification level
                                              (silent/toast/dashboard/urgent)
```

## Event Bus Topology

The event bus is the central nervous system connecting all components:

| Event Type | Publishers | Subscribers |
|-----------|-----------|-------------|
| `approval_request` | PromptDetector | Orchestrator (routes to ApprovalEngine) |
| `drift_detected` | DriftReporter | Orchestrator (routes to NotificationManager) |
| `action_taken` | ActionExecutor | Dashboard (real-time updates via WebSocket) |
| `escalation` | EscalationManager | Orchestrator (routes to NotificationManager) |
| `*` (wildcard) | Any | WebSocketManager (broadcasts to connected clients) |

### Event Flow Example

```
PromptDetector
    |
    | publish(ApprovalRequestEvent)
    v
EventBus._queue
    |
    | _process_event()
    v
Orchestrator._handle_approval_request()
    |
    | evaluate()
    v
ApprovalEngine
    |
    | record()
    v
ApprovalHistory (SQLite)
```

## Configuration Hierarchy

Settings are resolved in the following priority order (highest wins):

```
1. Environment Variables (KIRO_PILOT_* prefix)
      |
      v  (override)
2. User Config File (--config flag or ~/.kiro-pilot/config.yaml)
      |
      v  (override)
3. Default Config (config/default_config.yaml)
      |
      v  (fallback)
4. Pydantic Model Defaults (hardcoded in Settings class)
```

### Resolution Process

1. `load_settings()` reads the default YAML config
2. User overrides are deep-merged on top
3. The merged dict is passed to `Settings.from_dict()`
4. Pydantic-settings automatically applies environment variable overrides
5. Validation ensures all values are within acceptable ranges

## Component Dependencies

```
Orchestrator
├── EventBus (no deps)
├── ContextStore
│   ├── Embedder (sentence-transformers)
│   ├── DocumentChunker
│   └── ChromaDB (PersistentClient)
├── ApprovalEngine
│   ├── ContextStore (for context queries)
│   ├── EventBus (for escalation events)
│   ├── ApprovalHistory (SQLite)
│   ├── RuleSet
│   └── EscalationManager
├── DriftAnalyzer
│   ├── ContextStore (for plan queries)
│   ├── Embedder (for similarity)
│   └── DriftStrategies
├── DriftReporter
│   ├── EventBus (for publishing drift events)
│   └── DriftConfig
├── PromptDetector
│   ├── UIAutomationBackend (Mock or Windows)
│   ├── EventBus (for publishing requests)
│   └── UIConfig
├── ActionExecutor
│   ├── UIAutomationBackend
│   └── UIConfig
├── NotificationManager (no deps)
└── Dashboard (FastAPI)
    ├── EventBus
    ├── ApprovalHistory
    ├── EscalationManager
    └── WebSocketManager
```

## Threading and Concurrency Model

Kiro Pilot uses Python's asyncio for concurrency:

- **Main event loop** - Runs the orchestrator, event bus, and dashboard server
- **Background tasks** - Drift check timer, prompt detection polling
- **Thread pool** - Used for blocking operations (git subprocess, file I/O)
- **WebSocket connections** - Each client gets async send/receive

No thread locks are needed because all state mutations happen on the main event loop. The event bus queue provides ordered processing of events.

## Persistence

| Component | Storage | Location |
|-----------|---------|----------|
| Context Store | ChromaDB | `~/.kiro-pilot/chromadb/` |
| Approval History | SQLite | `~/.kiro-pilot/history.db` |
| Configuration | YAML | `config/` or `~/.kiro-pilot/config.yaml` |
| Screenshots | PNG files | `~/.kiro-pilot/screenshots/` |
