---
name: call-codex
description: Run the OpenAI Codex CLI (`codex exec`) as a worker for coding, review and analysis. Use when delegating a task to Codex or when the user asks to ask Codex.
---

# Call Codex

Checked with codex-cli 0.172.0 on Windows. Model names change often: pick one your account lists.

## Commands

On Windows call `codex.cmd`, not `codex.ps1` (PowerShell blocks the script shim). Elsewhere call `codex`.

Read-only question (safe default):

```powershell
"Summarise README.md in 2 lines." | codex.cmd exec --skip-git-repo-check --sandbox read-only -m <model> -c 'model_reasoning_effort="low"' -c 'mcp_servers={}' -o last.txt -
```

Implement a task from a file:

```powershell
Get-Content brief.md -Raw | codex.cmd exec --skip-git-repo-check --sandbox workspace-write -m <model> -c 'model_reasoning_effort="medium"' -c 'mcp_servers={}' -C <project-dir> -o last.txt -
```

Follow up on the last session (model and sandbox are inherited):

```powershell
"Now add a test." | codex.cmd exec --skip-git-repo-check resume --last
```

Review uncommitted work:

```powershell
codex.cmd exec review --uncommitted
```

## Quirks

- `-c 'mcp_servers={}'` stops every worker from starting its own MCP servers and saves memory.
- `-i <image>` is greedy. Put `--` after the last image, before the prompt.
- Effort levels: `low`, `medium`, `high`, `xhigh`.

## Rules

- State in the brief which files the worker owns. One writer per file.
- Read the output file and check the diff before you report success.
- Never put secrets in a prompt. Do not let a worker commit or push unless the user asked.
