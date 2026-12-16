# Herdr runtime

Herdr runs agents in terminal workspaces, tabs and panes the user can watch. The bundled `scripts/delegate` does **not** implement Herdr; you drive it through the `herdr` CLI, guided by the installed official Herdr skill, and record state with `delegate` commands (`record-event`, `set-execution-status`). Read `lifecycle.md` next to this file before starting.

## Gate (all must hold)
1. The user explicitly opted into Herdr (in this request or in config `runtime: herdr`, or `herdr.enabled: true`). Installation alone grants nothing.
2. `HERDR_ENV=1` is set to control the *current* Herdr session. If it is missing, don't control the session. In `auto`, use Headless if it is independently authorized and compatible; in strict `herdr`, stop and report.
3. The installed official Herdr skill has been read and is followed. `herdr --help` (and subcommand `--help`) is the source of truth for syntax; this skill doesn't hardcode flags.

## Safety rules
- Never run bare `herdr`; it may open an interactive TUI. Use `--help` or specific subcommands.
- Parse workspace, tab and pane IDs from real command output. Never invent or guess an ID.
- Use `--no-focus` (or the installed equivalent) for background work so the user's focus doesn't jump.
- Don't close user-owned workspaces, tabs, panes or sessions, and never stop the main Herdr server in an active session, without explicit permission. Only close panes you created, and only after their results are collected.
- Repository-trust options only after explicit user approval.
- If a prompt submission errors or times out, check the pane's state before retrying. The prompt may have been delivered; a blind retry duplicates work.

## Mapping to Delegate
Create one execution record per pane (`delegate execute --runtime herdr --external` registers it without spawning; see `delegate execute --help`), keep pane/tab/workspace IDs in `runtime_ref`, and map Herdr status to normalized states using `lifecycle.md`.
