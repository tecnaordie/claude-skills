---
name: call-agy
description: Run the Antigravity CLI (`agy`) headless as a Gemini worker. Use when delegating a task to Gemini or Antigravity.
---

# Call Antigravity (`agy`)

Checked with agy 1.6.4 on Windows. The executable is `%LOCALAPPDATA%\agy\bin\agy.exe`.

## Commands

```powershell
$agy = "$env:LOCALAPPDATA\agy\bin\agy.exe"
& $agy models   # list model ids
& $agy usage    # remaining quota
```

Read-only question:

```powershell
& $agy --model <model> --mode plan --print-timeout 120s -p "Summarise README.md in 2 lines."
```

Allow file edits:

```powershell
& $agy --model <model> --mode accept-edits -p "Read brief.md and change only the files it lists."
```

`--settings <file>` applies settings for one session only. Use it to deny commands you never want a headless worker to run, such as deletes or `git push`.

## Rules

- `--mode plan` may stop to write a plan and ask for approval instead of answering.
- Small cheap models fit bulk checks; larger ones fit planning and hard diagnosis.
- Treat the answer as a claim until you check it.
- Never put secrets in a prompt.
