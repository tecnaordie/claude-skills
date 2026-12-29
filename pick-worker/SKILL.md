---
name: pick-worker
description: Choose which agent (Claude, Codex, Gemini) and model should take a job, based on remaining subscription quota. Use before delegating work.
---

# Pick a worker

## 1. Read the quota

- Claude and Codex: the `limit` skill from [avenoxai/avenoxskills](https://github.com/avenoxai/avenoxskills) (MIT, not included here).
- Gemini: `agy usage`.

A window marked stale, expired or failed is **unknown**, not empty. Do not delegate to it blindly.

## 2. Apply the limits

- Keep at least 10% of every weekly window.
- One job may take at most 40% of a 5-hour window. Split larger jobs.
- A full 5-hour window that resets within 30 minutes: wait.
- The fullest valid window of a pool decides.

## 3. Choose by job

| Job | First choice | Why |
|---|---|---|
| Heavy coding | Codex, strong model | long autonomous runs |
| Critical review | Claude Opus | never let the writer review their own work |
| Everyday fixes, second opinion | Claude Sonnet or Codex mid model | |
| Bulk checks, logs, renames | Haiku, small Codex or small Gemini model | cheap |
| Watching video or listening to audio | Gemini | multimodal |

Between equal choices, take the pool with the most quota left per remaining day, so all pools run out together at the weekly reset.

## 4. Hand over

Use `call-claude`, `call-codex` or `call-agy`. Check the result before you report it.
