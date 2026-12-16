# Herdr runtime

Herdr is an independent runtime implementing the shared runtime contract. It
drives agents inside user-visible Herdr panes instead of spawning headless
processes.

## Safety requirements (all mandatory)

1. **Explicit opt-in**: `runtimes.herdr.authorized: true` in trusted (user
   level) configuration. Installation proves nothing.
2. **Current-session control**: requires `HERDR_ENV=1` in the environment.
   Without it, current-session operations are refused with an actionable
   error.
3. **Never run bare `herdr`** (interactive TUI). The only exploratory command
   is `herdr --help`.
4. **Never invent IDs.** Workspace/tab/pane/session IDs come only from real
   command output. The runtime refuses to start without user-configured
   command templates (`runtimes.herdr.start_command`, `pane_id`).
5. **`--no-focus`** for background work where the CLI supports it.
6. **Never close or stop user-owned workspaces, tabs, panes, or the main
   server** without explicit permission.
7. **No fallback**: an explicitly selected Herdr that is unavailable fails;
   it never silently switches to headless.

## Configuration

```yaml
runtimes:
  herdr:
    authorized: true          # explicit opt-in (trusted config only)
    start_command: "user-configured template"
    pane_id: "user-configured template or discovered ID"
```

Because template syntax is host- and version-specific, the runtime
executes only what the user configures and classifies output conservatively
(`idle` → `unknown`). Read the installed Herdr Skill instructions and
`herdr --help` before filling in templates. Lifecycle guidance:
[runtimes/herdr/lifecycle.md](runtimes/herdr/lifecycle.md).

## Status of this runtime

Implemented against the contract (opt-in enforcement, session-safety checks,
template-driven start/poll/cancel, conservative state classification) and
covered by unit tests with mocked command output.

**Live-session validated (2026-12-14, herdr 0.9.5)**:
`tests/test_herdr_live.py` starts a real headless session in an isolated
test-owned config, verifies the opt-in and `HERDR_ENV=1` guards fire, drives
real panes with IDs from real command output, executes the configured
`start_command` template against the live pane, runs a real opencode agent
inside a pane, and tears the session down with an explicit orphan check.
Bare `herdr` (TUI) and `herdr server stop` are never invoked; teardown is
session-scoped. Driving panes in a user-owned active session remains
unvalidated by design.
