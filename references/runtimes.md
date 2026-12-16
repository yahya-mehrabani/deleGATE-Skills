# Runtimes

## Selection

`runtime: auto | headless | herdr` in config. Selection is STRICT:

- `headless`: direct process execution with stdout/stderr capture.
- `herdr`: multiplexer runtime; ONLY on explicit opt-in
  (`runtime: herdr` or equivalent user instruction).
- `auto`: prefers headless. Herdr is never auto-selected.
- No silent fallback, ever. An unavailable selected runtime is a hard error
  (`herdr_unavailable`, exit 1) with actionable detail. Verified:
  `run` on a `runtime: herdr` repo without herdr installed fails rc 1.

## Herdr rules (from the governing spec)

- Controlling the CURRENT session requires `HERDR_ENV=1` in the environment;
  the CLI refuses herdr operations without it.
- Never run bare `herdr` for discovery/probing. `delegate herdr-check` is
  the only probe and it executes nothing: it reports
  `{installed: false, operations_attempted: 0}` when herdr is absent.
- Never invent workspace/tab/pane IDs; never close user-owned Herdr
  objects without permission.

## Headless execution mechanics

- Wrapper script (`<eid>.wrap`) self-reports its pid to `<eid>.pid`, decodes
  base64 argv, runs `( exec "$@" )` with stdout/stderr to `<eid>.out` /
  `<eid>.err`, exit code to `<eid>.rc`, done marker to `<eid>.done`.
- Background-capable hosts: monitored poll on the done marker with deadline;
  TERM -> grace -> KILL on cancel/timeout.
- Non-background-capable hosts (the verification host: `&` runs
  synchronously, `$!` is always 0): synchronous fallback with post-hoc
  `timeout_unterminated` classification. This is recorded honestly in the
  execution detail; it is never hidden.
- Every attempt gets a NEW Execution ID (duplicate prevention is per ACTIVE
  execution, so retries after completion are separate records).
