---
name: call-claude
description: Run Claude Code headless (`claude -p`) as a worker from another agent. Use when delegating a task to Claude (Sonnet, Opus, Haiku) or when the user asks to ask Claude.
---

# Call Claude Code

Checked with Claude Code 2.1.210 on Windows.

## Before the call

Check the remaining quota (see `pick-worker`). A window that is stale or unreadable is unknown, not empty.

## Models

| `--model` | Use for | `--effort` |
|---|---|---|
| `haiku` | formatting, bulk classification, quick checks | `low` |
| `sonnet` | normal coding, second opinion | `medium` |
| `opus` | architecture, security, critical review | `high` |

## Commands

Read-only question (safe default):

```powershell
"" | claude -p "Read README.md and summarise it in 2 lines." --model haiku --permission-mode plan --output-format text --no-session-persistence
```

Review with a long brief from a file:

```powershell
Get-Content brief.md -Raw | claude -p --model opus --effort high --permission-mode plan --no-session-persistence
```

Allow file edits, only when the task needs them:

```powershell
"" | claude -p "Read brief.md and change only the files it lists." --model sonnet --permission-mode acceptEdits
```

## Rules

- Windows: pipe an empty string in (`"" | claude -p ...`), or it waits for stdin and prints a warning.
- If it reports an expired OAuth session, ask the user to run `claude auth login`.
- The worker sees only your prompt. Give it the goal, the files it may change, and what done looks like.
- Treat its answer as a claim until you check it.
- Never put secrets in a prompt. Do not let a worker commit or push unless the user asked.
