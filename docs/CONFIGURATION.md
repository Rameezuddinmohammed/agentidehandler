# Configuration Reference

Kiro Pilot uses a layered configuration system. Settings can come from YAML files, environment variables, or be set at runtime via the CLI.

## Priority Order

1. **Environment variables** (highest priority)
2. **User config file** (`--config` flag or `~/.kiro-pilot/config.yaml`)
3. **Default config** (`config/default_config.yaml`)
4. **Built-in defaults** (Pydantic model defaults)

## All Settings

### Context Store (`context_store`)

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `embedding_model` | str | `all-MiniLM-L6-v2` | Sentence-transformers model for embeddings |
| `chunk_size` | int | `512` | Maximum tokens per document chunk |
| `similarity_threshold` | float | `0.7` | Minimum similarity score for search results |

### Approval Engine (`approval`)

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `auto_approve_threshold` | float | `0.8` | Confidence above which actions are auto-approved without human input |
| `escalation_threshold` | float | `0.4` | Confidence below which actions are escalated to a human |
| `default_trust_level` | float | `0.5` | Base trust level when no relevant context is found |
| `max_auto_approvals_per_minute` | int | `10` | Rate limit to prevent runaway auto-approvals |

### Drift Detection (`drift`)

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `check_interval_seconds` | int | `30` | Seconds between drift checks |
| `drift_threshold` | float | `0.3` | Score (0.0-1.0) above which drift is reported |
| `strictness_level` | enum | `medium` | One of: `low`, `medium`, `high`, `adaptive` |

### UI Automation (`ui`)

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `poll_interval_ms` | int | `500` | Milliseconds between UI polling cycles |
| `window_title_pattern` | str | `.*(?:Kiro\|Visual Studio Code).*` | Regex pattern for target window |
| `screenshot_on_action` | bool | `true` | Capture before/after screenshots on each action |

### Dashboard (`dashboard`)

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `host` | str | `127.0.0.1` | Network interface to bind |
| `port` | int | `8080` | HTTP port for the dashboard |
| `notification_level` | str | `info` | Minimum level for notifications (silent, info, warning, error) |

## Example Configurations

### Paranoid Mode

Low auto-approve threshold, frequent drift checks, high escalation rate. Good for critical projects or early adoption.

```yaml
# config/paranoid.yaml
approval:
  auto_approve_threshold: 0.95
  escalation_threshold: 0.7
  default_trust_level: 0.3
  max_auto_approvals_per_minute: 3

drift:
  check_interval_seconds: 15
  drift_threshold: 0.2
  strictness_level: high

ui:
  poll_interval_ms: 250
  screenshot_on_action: true

dashboard:
  notification_level: info
```

With this configuration:
- Only very high-confidence actions (>95%) are auto-approved
- Most actions (confidence <70%) are escalated to a human
- Drift is checked every 15 seconds with a low threshold
- UI is polled very frequently (250ms)
- All screenshots are captured for audit

### Relaxed Mode

High auto-approve threshold, infrequent drift checks, minimal escalation. Good for well-understood projects with established patterns.

```yaml
# config/relaxed.yaml
approval:
  auto_approve_threshold: 0.5
  escalation_threshold: 0.2
  default_trust_level: 0.7
  max_auto_approvals_per_minute: 30

drift:
  check_interval_seconds: 120
  drift_threshold: 0.6
  strictness_level: low

ui:
  poll_interval_ms: 1000
  screenshot_on_action: false

dashboard:
  notification_level: warning
```

With this configuration:
- Actions with moderate confidence (>50%) are auto-approved
- Only very low-confidence actions (<20%) are escalated
- Drift is checked every 2 minutes with a high threshold
- UI polling is less frequent (1 second)
- Screenshots are disabled for performance
- Only warnings and above trigger notifications

### Adaptive Mode (Default)

Balanced settings that work well out of the box. The system learns and adjusts over time.

```yaml
# config/adaptive.yaml
approval:
  auto_approve_threshold: 0.8
  escalation_threshold: 0.4
  default_trust_level: 0.5
  max_auto_approvals_per_minute: 10

drift:
  check_interval_seconds: 30
  drift_threshold: 0.3
  strictness_level: adaptive

ui:
  poll_interval_ms: 500
  screenshot_on_action: true

dashboard:
  host: "127.0.0.1"
  port: 8080
  notification_level: info
```

## Environment Variable Override Format

All settings can be overridden via environment variables. The format is:

```
KIRO_PILOT_<SECTION>__<KEY>=<VALUE>
```

Note the double underscore (`__`) as the nested delimiter.

### Examples

```bash
# Override approval thresholds
export KIRO_PILOT_APPROVAL__AUTO_APPROVE_THRESHOLD=0.9
export KIRO_PILOT_APPROVAL__ESCALATION_THRESHOLD=0.3
export KIRO_PILOT_APPROVAL__MAX_AUTO_APPROVALS_PER_MINUTE=20

# Override drift settings
export KIRO_PILOT_DRIFT__CHECK_INTERVAL_SECONDS=60
export KIRO_PILOT_DRIFT__DRIFT_THRESHOLD=0.5
export KIRO_PILOT_DRIFT__STRICTNESS_LEVEL=high

# Override dashboard
export KIRO_PILOT_DASHBOARD__HOST=0.0.0.0
export KIRO_PILOT_DASHBOARD__PORT=9000

# Override UI automation
export KIRO_PILOT_UI__POLL_INTERVAL_MS=250
export KIRO_PILOT_UI__SCREENSHOT_ON_ACTION=false
```

## Runtime Configuration Updates

While the agent is running, some settings can be updated via the dashboard API:

```bash
# Update approval threshold
curl -X POST http://127.0.0.1:8080/api/config \
  -H "Content-Type: application/json" \
  -d '{"settings": {"approval": {"auto_approve_threshold": 0.9}}}'
```

Or via the CLI:

```bash
kiro-pilot config --set approval.auto_approve_threshold 0.9
```

Note: Runtime changes are not persisted to the config file. They apply only to the current session.

## Configuration File Locations

The system looks for configuration in these locations:

1. Path specified by `--config` flag (CLI)
2. `~/.kiro-pilot/config.yaml` (user home directory)
3. `./config/default_config.yaml` (project directory)

If no configuration file is found, built-in Pydantic model defaults are used.
