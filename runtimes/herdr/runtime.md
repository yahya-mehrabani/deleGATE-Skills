# Herdr Runtime

Independent terminal-pane runtime implemented in `scripts/delegate_lib/runtimes/herdr.py` driving the `herdr` CLI behind the shared `RuntimeContract`.

## Authorization & Environment Gate (All Mandatory)
1. **Explicit opt-in required:** `herdr.enabled: true`, `runtime: herdr`, or `--runtime herdr`. Installation alone grants no permission.
2. **Session control requires `HERDR_ENV=1`:** Controlling the current Herdr session without `HERDR_ENV=1` is refused. Strict `herdr` mode fails rather than falling back to Headless.
3. **Follow the official Herdr Skill & `herdr --help`:** Never execute bare `herdr` (it may open an interactive TUI).

## Safety Invariants
- Parse workspace (`w1`), tab (`w1:t1`), and pane (`w1:p1`) IDs exclusively from real JSON command output; never invent IDs.
- Always pass `--no-focus` when creating sibling panes (`herdr pane split --current --direction <right|down> --cwd <workdir> --no-focus`) so user focus stays undisturbed.
- Never close user-owned workspaces, tabs, panes, or sessions, and never run `herdr server stop` in an active session. Cleanup closes only panes flagged `delegate_created_pane: true`.
- Never use `--trust-repository` without explicit user verification.
- Never auto-retry `herdr agent prompt` on timeout or error; inspect `herdr agent get` and `herdr agent read` first because the prompt may already have been delivered.
