# System Architecture - Kiro Pilot

## High-Level Architecture

```
+-------------------+     +------------------+     +----------------+
|   VS Code / Kiro  | --> | Approval Engine  | --> |   Dashboard    |
+-------------------+     +------------------+     +----------------+
         |                        |                        ^
         v                        v                        |
+-------------------+     +------------------+     +----------------+
|  UI Automation    |     | Context Store    |     | Drift Detector |
+-------------------+     +------------------+     +----------------+
```

## Component Details

### Context Store

**Purpose:** Semantic knowledge base for project documents.

**Technology:**
- ChromaDB for vector storage (persistent, local)
- sentence-transformers (all-MiniLM-L6-v2) for embeddings
- watchdog for file system monitoring

**Design Decisions:**
- Local-only storage for security
- Chunk size of 512 tokens balances context and precision
- Cosine similarity for relevance scoring
- Automatic re-indexing on file changes

**Data Flow:**
1. Documents ingested from filesystem or API
2. Chunked by section headings and paragraph boundaries
3. Each chunk embedded into 384-dimensional vector
4. Stored in ChromaDB with metadata (type, source, section)
5. Retrieved via semantic similarity search

### Approval Engine

**Purpose:** Automated decision-making for agent actions.

**Architecture:**
- Rule-based primary evaluation
- Context-enhanced secondary evaluation
- Confidence scoring and threshold logic
- Escalation pathway for uncertain decisions

**Decision Flow:**
1. Receive approval request with action details
2. Classify risk level based on action type and scope
3. Query context store for relevant guidelines
4. Evaluate against configured rules
5. Apply confidence threshold
6. Return decision or escalate

### Drift Detector

**Purpose:** Monitor alignment between plan and execution.

**Detection Methods:**
- File system change comparison
- Action pattern analysis
- Resource usage monitoring
- Timeline deviation tracking

### Event Bus

**Purpose:** Asynchronous communication between components.

**Design:**
- Publish/subscribe pattern
- Typed events with metadata
- History buffer for replay
- Wildcard subscriptions for monitoring

### Dashboard

**Purpose:** Human oversight and control interface.

**Technology:**
- FastAPI backend with WebSocket support
- Real-time event streaming
- REST API for history and configuration

## Security Considerations

- All data remains local to the developer's machine
- No sensitive data transmitted externally
- Approval decisions logged with full context for audit
- Configuration changes require explicit confirmation

## Scalability

The system is designed for single-developer use but architected to handle:
- Up to 10,000 documents in the context store
- 100+ approval decisions per session
- Real-time monitoring with sub-second latency

## Error Handling

- Component failures are isolated (circuit breaker pattern)
- Graceful degradation: if context store is unavailable, approval engine uses cached rules
- Automatic restart of crashed components
- All errors logged to dashboard for visibility
