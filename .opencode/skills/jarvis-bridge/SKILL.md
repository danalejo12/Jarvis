---
name: jarvis-bridge
description: "Use when JARVIS (the Python desktop app) needs to invoke opencode for autonomous work, or when the user wants to start an autonomous coding session on a specific project folder. Also use for managing long-running autonomous tasks, checking their status, or stopping them."
---

# JARVIS-opencode Bridge

This skill enables communication between JARVIS (Python desktop app at `C:\Users\velas\JARVIS`) and opencode for autonomous software engineering work.

## Architecture

```
JARVIS GUI → JARVIS Core → OpenCodeManager → opencode CLI → LLM + Tools
                ↑                                        ↓
            Events ← ← ← ← ← ← ← ← ← ← ← ← ← ← Results
```

## Key Paths
- JARVIS root: `C:\Users\velas\JARVIS`
- opencode binary: `C:\Users\velas\.opencode\bin\opencode.exe`
- opencode config: `C:\Users\velas\JARVIS\opencode.json`
- Session logs: `C:\Users\velas\JARVIS\data\opencode_sessions\`
- Task queue: `C:\Users\velas\JARVIS\data\opencode_queue.json`

## Autonomous Work Protocol

### Starting a session
When JARVIS needs opencode to work on a project:
1. The user selects a folder via the file explorer panel
2. JARVIS creates an `opencode.json` in that folder (if not present)
3. JARVIS invokes opencode with the task instructions
4. opencode works autonomously, writing results to a log file
5. JARVIS monitors the session and reports status to the GUI

### Session lifecycle
- `created` → `running` → `completed` | `failed` | `cancelled`
- Each session has a unique ID, log file, and status
- Sessions can be paused, resumed, or cancelled from the GUI

### Multi-day tasks
For tasks that span multiple days:
1. Break the task into smaller subtasks
2. Each subtask runs as a separate opencode session
3. Results are persisted in the session log
4. JARVIS can resume where it left off on restart

## File Explorer Integration
The JARVIS GUI provides a file explorer panel that:
- Shows the local filesystem
- Allows selecting project folders
- Shows project structure and key files
- Launches opencode sessions on selected folders

## Commands
- `/opencode start <folder> <task>` - Start autonomous work
- `/opencode status` - Check running sessions
- `/opencode stop <session_id>` - Cancel a session
- `/opencode log <session_id>` - View session output
