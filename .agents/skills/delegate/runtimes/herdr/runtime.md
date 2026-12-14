# Herdr Runtime

Execution through Herdr-managed workspaces/tabs/panes. **Implemented and
LIVE-integration-tested against herdr 0.9.5 (2026-12-14).** Every guard below
is enforced in code (`scripts/delegatelib/runtimes/herdr.py`); read
`lifecycle.md` for the state model. The pane lifecycle is real: it executes
operator-supplied command templates validated against the LIVE
`herdr --help` (+ per-group help via the sanctioned read-only
`herdr <group>` discovery), and every pane/workspace identifier comes from
parsed JSON responses — never invented.

Live-verified interface facts (herdr 0.9.5):
- `herdr workspace create --label X` → `.result.root_pane.pane_id`
- `herdr pane run <pane> "<cmd>"` — silent on success (exit 0, no JSON)
- `herdr pane wait-output <pane> --match T --timeout MS` → JSON `output_matched`;
  the TYPED COMMAND LINE IS ECHOED into the pane, so markers must be
  output-unique (the runtime documents and tests this)
- `herdr pane read <pane> --source recent-unwrapped --lines N` → PLAIN TEXT
- `herdr pane process-info --pane <pane>` → foreground process list
  (shell-only = idle; anything else = working)
- `herdr pane send-keys <pane> ctrl+c` — silent on success (staged cancel)
- `herdr pane close <pane>` / `herdr workspace close <id>` — destructive,
  require explicit permission + validated templates
- `herdr --skill` prints the official agent skill file; the runtime's
  contract ("read the installed official Herdr Skill first") is satisfied by
  consulting it and `herdr --help` as the syntax authority.
- HERDR_CONFIG_PATH does NOT relocate the API socket in 0.9.5 (it stays under
  `~/.config/herdr/`): socket isolation for tests is unavailable via env var.


## Mandatory safety contract (enforced)

1. Explicit opt-in: `runtimes.herdr.enabled: true` in the USER-level config.
   Installation authorizes nothing.
2. Controlling the current session requires `HERDR_ENV=1` in the environment.
3. Read the installed official Herdr Skill instructions first; treat
   `herdr --help` as the authoritative syntax reference.
4. NEVER execute bare `herdr` (interactive TUI risk) — the runtime rejects it
   structurally. Also rejected: server stop/shutdown patterns.
5. Workspace/tab/pane IDs come only from real command output. Never invented.
6. `--no-focus` for background work where supported.
7. Never close user-owned workspaces/tabs/panes/sessions without explicit
   permission; never stop the main Herdr server.
8. Never retry an uncertain prompt submission without checking execution
   state first (duplicate submission is worse than a lost one).
9. Strict herdr selection NEVER falls back to headless.

## Because syntax must not be invented

Pane lifecycle commands (create pane, submit prompt, read output) require
operator-provided `runtimes.herdr.command_templates` (create_pane /
submit_prompt / read_output), each validated against the live `herdr --help`
output before use. Without validated templates the runtime refuses with an
explicit error instead of guessing syntax. This is the documented gap — see
`docs/implementation-report.md`.

## Lifecycle states

Normalized: `working | idle | blocked | done | unknown`.

- `idle`/`done` does not prove background operations or subagents finished —
  verify with actual output before accepting.
- `blocked` may need approval or user input — surface to the user, don't guess.
- Timeout/submission errors are never treated as proof of non-submission.
