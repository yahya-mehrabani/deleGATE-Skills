# OpenCode adapter (`opencode`)

Command: `opencode run --format json [-m M] [--auto]` (prompt via stdin)

Verified against the installed OpenCode CLI **1.19.6** (see
`tests/test_real_clis.py`):

- The prompt is read from **stdin** (keeps credentials out of argv);
  `--format json` emits JSONL events — `text` parts carry the response,
  `step_finish` (reason `stop`) marks normal completion.
- Model selection via `-m provider/model`; `opencode models` enumerates
  available identifiers. Reasoning effort has **no** verified canonical
  mapping: `--variant` exists but is provider-specific and failed
  server-side in testing, so requested efforts are rejected rather than
  silently mapped.
- **In-band errors arrive as JSON events with exit code 0** — the exit code
  alone never proves success; the parser marks `type: "error"` events as
  failures.
- Non-interactive file writes require the CLI's `--auto` permission flag,
  which auto-approves permission prompts. The adapter adds it only on
  explicit opt-in (`agents.config.opencode.auto_approve: true`), never by
  default.
- Some listed free models return server-side `UnknownError`; model
  availability is not guaranteed by this adapter.

Status: **verified against opencode 1.19.6** — discovery, version detection,
real model enumeration, command construction, event parsing, in-band error
classification, end-to-end execution, worktree execution, and concurrent
redundant execution (two instances, same task, same file).
