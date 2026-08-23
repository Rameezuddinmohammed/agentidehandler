# Windows Setup Guide

This guide covers installing and configuring Kiro Pilot on Windows for production use with VS Code and the Kiro AI extension.

## Prerequisites

- **Windows 10/11** (64-bit)
- **Python 3.11+** (from python.org or Microsoft Store)
- **pip** (included with Python installer)
- **VS Code** with Kiro extension installed
- **Git** (optional, for drift detection features)

## Installation

### Step 1: Install Python

1. Download Python 3.11+ from [python.org](https://www.python.org/downloads/windows/)
2. During installation, check "Add Python to PATH"
3. Verify installation:

```powershell
python --version
# Should show Python 3.11.x or higher
```

### Step 2: Create a Virtual Environment

```powershell
# Create a directory for Kiro Pilot
mkdir C:\KiroPilot
cd C:\KiroPilot

# Create virtual environment
python -m venv .venv

# Activate it
.\.venv\Scripts\Activate.ps1
```

### Step 3: Install Kiro Pilot

```powershell
# Install from source
pip install -e '.[dev]'

# Or install just the runtime dependencies
pip install .
```

### Step 4: Install pywinauto (Windows UI Automation)

```powershell
pip install pywinauto
```

This enables the Windows UI automation backend for detecting and interacting with VS Code permission dialogs.

### Step 5: Verify Installation

```powershell
kiro-pilot --version
kiro-pilot --help
```

## Configuring Window Detection

Kiro Pilot needs to identify the VS Code/Kiro window to monitor for permission prompts.

### Default Pattern

The default window title pattern matches both VS Code and Kiro:

```
.*(?:Kiro|Visual Studio Code).*
```

### Custom Pattern

If your window titles differ (e.g., VS Code Insiders, custom title bar), update the config:

```yaml
# ~/.kiro-pilot/config.yaml
ui:
  window_title_pattern: ".*(?:Kiro|Code - Insiders|Visual Studio Code).*"
```

### Finding Your Window Title

To find the exact window title:

1. Open VS Code/Kiro
2. Run in PowerShell:

```powershell
Get-Process | Where-Object {$_.MainWindowTitle -ne ""} | Select-Object ProcessName, MainWindowTitle
```

3. Look for the Code or Kiro entry and adjust the pattern accordingly

## Running as a Windows Startup Service

### Option 1: Task Scheduler (Recommended)

1. Open Task Scheduler (`taskschd.msc`)
2. Click "Create Task" (not "Create Basic Task")
3. **General tab:**
   - Name: `Kiro Pilot Agent`
   - Run whether user is logged on or not: No (run only when logged on)
   - Run with highest privileges: Check this box
4. **Triggers tab:**
   - New trigger: "At log on"
   - Specific user: Your username
5. **Actions tab:**
   - New action: "Start a program"
   - Program: `C:\KiroPilot\.venv\Scripts\python.exe`
   - Arguments: `-m kiro_pilot start`
   - Start in: `C:\KiroPilot`
6. **Conditions tab:**
   - Uncheck "Start only if on AC power"
7. **Settings tab:**
   - Allow task to be run on demand: Yes
   - If the task fails, restart every: 1 minute
   - Stop the task if it runs longer than: (leave unchecked)

### Option 2: PowerShell Startup Script

Create a script at `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\start-kiro-pilot.bat`:

```batch
@echo off
cd C:\KiroPilot
call .venv\Scripts\activate.bat
start /B python -m kiro_pilot start
```

### Option 3: Windows Service (Advanced)

For running as a proper Windows service, use `nssm` (Non-Sucking Service Manager):

```powershell
# Download nssm from https://nssm.cc/
nssm install KiroPilot "C:\KiroPilot\.venv\Scripts\python.exe" "-m kiro_pilot start"
nssm set KiroPilot AppDirectory "C:\KiroPilot"
nssm start KiroPilot
```

## Configuration

Create your configuration at `~/.kiro-pilot/config.yaml`:

```yaml
approval:
  auto_approve_threshold: 0.8
  escalation_threshold: 0.4

drift:
  check_interval_seconds: 30
  strictness_level: medium

ui:
  poll_interval_ms: 500
  window_title_pattern: ".*(?:Kiro|Visual Studio Code).*"
  screenshot_on_action: true

dashboard:
  host: "127.0.0.1"
  port: 8080
```

## Ingesting Your Project Documents

Before the agent can make informed decisions, ingest your project documentation:

```powershell
# Ingest your PRD
kiro-pilot ingest docs\PRD.md --type prd

# Ingest your architecture doc
kiro-pilot ingest docs\architecture.md --type architecture

# Ingest all docs in a directory
kiro-pilot ingest docs\ --type spec
```

## Troubleshooting

### Window Not Detected

**Symptom:** Agent starts but never detects any prompts.

**Solutions:**
1. Verify the window title pattern matches your VS Code window:
   ```powershell
   Get-Process | Where-Object {$_.MainWindowTitle -match "Code|Kiro"}
   ```
2. Make sure VS Code is running and visible (not minimized)
3. Check that `pywinauto` is installed: `pip show pywinauto`
4. Try running with admin privileges

### Permission Errors

**Symptom:** `Access denied` or `Permission error` when trying to interact with VS Code.

**Solutions:**
1. Run Kiro Pilot with the same privilege level as VS Code
2. If VS Code runs as administrator, Kiro Pilot must also run as administrator
3. Check Windows UAC settings

### ChromaDB Errors

**Symptom:** Errors about SQLite or ChromaDB on startup.

**Solutions:**
1. Ensure you have write access to `~/.kiro-pilot/chromadb/`
2. Delete the database and re-ingest: `rmdir /s %USERPROFILE%\.kiro-pilot\chromadb`
3. Check that no other process has the database locked

### High CPU Usage

**Symptom:** Kiro Pilot uses significant CPU.

**Solutions:**
1. Increase poll interval: `ui.poll_interval_ms: 1000`
2. Increase drift check interval: `drift.check_interval_seconds: 60`
3. Disable screenshots: `ui.screenshot_on_action: false`

### Dashboard Not Accessible

**Symptom:** Cannot open dashboard in browser.

**Solutions:**
1. Check the port is not in use: `netstat -an | findstr :8080`
2. Try a different port: `kiro-pilot start --port 9090`
3. Check Windows Firewall is not blocking the port
4. Ensure you are accessing `http://127.0.0.1:8080` (not https)

### Agent Crashes on Startup

**Symptom:** Agent exits immediately after starting.

**Solutions:**
1. Check Python version: `python --version` (must be 3.11+)
2. Verify all dependencies: `pip check`
3. Run with verbose logging: set environment variable `KIRO_PILOT_LOG_LEVEL=DEBUG`
4. Check for port conflicts on the dashboard port

## Updating

To update Kiro Pilot:

```powershell
cd C:\KiroPilot
.\.venv\Scripts\Activate.ps1
git pull  # if installed from git
pip install -e .
```

If running as a service, restart it after updating:

```powershell
# Task Scheduler
schtasks /End /TN "Kiro Pilot Agent"
schtasks /Run /TN "Kiro Pilot Agent"

# Or nssm
nssm restart KiroPilot
```
