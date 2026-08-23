# Product Requirements Document - Kiro Pilot

## Overview

Kiro Pilot is a local supervisory agent that monitors and guides the Kiro AI tool
running in VS Code. It provides a safety net of automated approvals, drift detection,
and context-aware decision making to ensure AI-generated actions remain aligned with
the developer's intent.

## Problem Statement

When an AI agent operates semi-autonomously in a development environment, it can
drift from the original plan, make decisions that conflict with project architecture,
or take actions that require human approval. Currently, developers must manually
monitor every action, breaking their flow and reducing productivity.

## Key Features

### F1: Context Store (Semantic Knowledge Base)

The system maintains a semantic knowledge base containing:
- Product requirement documents (PRDs)
- Architecture decisions and diagrams
- Implementation plans and timelines
- Historical approval decisions

Documents are automatically chunked, embedded, and indexed for fast semantic retrieval.

### F2: Automated Approval Engine

The approval engine evaluates each action request against:
- The current project context (from the context store)
- Configurable approval rules
- Historical patterns of approved/rejected actions
- Risk assessment based on action type and scope

Low-risk actions (e.g., creating test files) are auto-approved.
High-risk actions (e.g., modifying production config) require human confirmation.

### F3: Drift Detection

Continuously compares the AI agent's actual behavior against the approved plan:
- Tracks file changes and compares to planned modifications
- Monitors API calls and resource usage
- Alerts when actions deviate significantly from the plan
- Provides recommendations for course correction

### F4: Dashboard and Notifications

A local web dashboard showing:
- Real-time action stream
- Approval decisions and reasoning
- Drift indicators
- Manual override controls

## Non-Functional Requirements

### Performance
- Approval decisions within 500ms
- Context retrieval within 200ms
- Dashboard updates within 1 second

### Security
- All data stored locally
- No external API calls for sensitive content
- Encrypted storage for credentials

### Reliability
- 99.9% uptime during development sessions
- Graceful degradation if components fail
- Automatic recovery from crashes

## Success Metrics

- Reduce manual approval interventions by 80%
- Detect plan drift within 30 seconds
- Zero false-positive auto-approvals of high-risk actions
