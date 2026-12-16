# Host compatibility

Host compatibility must be assessed against real hosts. Where a host was not
available in the implementation environment, entries are recorded as
**To validate — unknown**, never assumed.

| Capability | Claude Code | OpenAI Codex CLI | Google Antigravity | Other hosts |
|---|---|---|---|---|
| Skill discovery | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Skill invocation (`/delegate`) | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Reference file loading | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Relative-path script calls | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Script exec permissions | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Shell execution of execution layer | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Environment variable pass-through | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Background processes / long runs | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Output collection | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Context limits for SKILL.md progressive disclosure | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Runtime integration (headless/herdr) | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |
| Security behavior (sandbox flags, permissions) | To validate — unknown | To validate — unknown | To validate — unknown | To validate — unknown |

The matrix rows stay unvalidated on purpose: the implementation environment
does not run any of the target hosts, and installing an agent CLI is not the
same as the delegate skill being discoverable, invocable, and permission-safe
inside that host's skill system. Each row must be filled in only after the
skill actually runs inside that host.

## What was validated in the implementation environment

Validated on 2026-12-14 with opencode 1.19.6, herdr 0.9.5, git 2.47.3,
Python 3.12.14. These are **agent CLI and runtime** integrations, not host
integrations — they exercise the execution layer's adapters and runtimes from
a plain shell, not any host's skill-loading behavior:

- `opencode` 1.19.6 (official installer): discovery, version detection, real
  model enumeration, command construction, JSONL event parsing, in-band error
  classification, real end-to-end executions, a repo-modifying execution in a
  real git worktree, and two concurrent real executions of one task in
  execution-scoped worktrees on the same file
  (`tests/test_real_clis.py` — real spawn, real provider, persisted results;
  these tests skip honestly when the CLI is absent).
- `herdr` 0.9.5 (official installer): **live session control**
  (`tests/test_herdr_live.py`) — real headless session in an isolated
  test-owned config/session, §6.4 guards (opt-in, `HERDR_ENV=1`, no bare
  `herdr`, no `herdr server stop`), real pane create/run/wait/read from real
  IDs, template start+poll against the live pane, a real opencode agent run
  inside a pane, session-scoped teardown with an explicit orphan check.
  Driving panes in a user-owned active session remains unvalidated by design.
- `claude`, `codex`, `gemini` CLIs: not installed, and no provider API keys
  were available; their adapters remain fixture-tested only.
- Target hosts (Claude Code, Codex CLI, Antigravity): none ran this skill;
  the matrix above stays unvalidated.

The distinction this section encodes is deliberate and is also tracked in the
conformance audit ([conformance-audit.md](conformance-audit.md), §20 row):
**agent-CLI integration is validated** (opencode execution, herdr session
control, real-git worktrees) while **host compatibility is not** — no target
host's skill discovery, invocation, permission model, or skill-loading
behavior has executed this skill, so every host column remains
"To validate — unknown".

## Design provisions for portability

- The execution layer is plain Python 3 stdlib invoked via an executable
  script; it needs only a POSIX shell and python3.
- All paths are resolved from explicit `--repo-root` or the current working
  directory; no host-specific assumptions.
- Agent adapters are separate from host assumptions: a host that cannot spawn
  `claude`/`codex` simply discovers them as not installed.
- SKILL.md uses progressive disclosure (core/, runtimes/, agents/, workflows/,
  docs references) so hosts with limited context load only what they need.
- Unknown compatibility is never filled in by assumption; validate each row on
  a real host and update this table.
