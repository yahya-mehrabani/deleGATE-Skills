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

The matrix rows stay unvalidated on purpose: the consolidation environment
does not run any of the target hosts, and installing an agent CLI is not the
same as the delegate skill being discoverable, invocable, and permission-safe
inside that host's skill system. Each row must be filled in only after the
skill actually runs inside that host.

## What was validated in the implementation environment

Validated in the consolidation environment with pytest 9.0.2, Python 3.12,
git 2.x, POSIX flock: **197 tests (177 passed + 20 honest skips)** across
the full suite (see [testing.md](testing.md)). These are **agent-CLI and
runtime** integrations, not host integrations.

From the vibe-code validation lineage (re-runnable wherever the CLIs are
installed): `opencode` 1.19.6 discovery/parsing/E2E/worktree/redundant
execution; `herdr` 0.9.5 live session control with session-scoped teardown.
`claude`, `codex`, `gemini` CLIs were not installed here and no provider
credentials were available; their adapters remain fixture-tested only.

## Platform notes (POSIX-verified, others unknown)

- Locking uses POSIX `flock` (`dgate/locking.py`); Windows `msvcrt` locking
  is deliberately **not** claimed. Process identity (`/proc` start time) is
  Linux-specific; on other platforms identity is conservative `None` and
  PID-reuse detection degrades to "cannot verify" rather than guessing.
- The execution layer is plain Python 3 stdlib invoked via an executable
  script; it needs only a POSIX shell and python3.
- All paths are resolved from explicit `--repo-root` or the current working
  directory; no host-specific assumptions.
- SKILL.md uses progressive disclosure (core/, runtimes/, agents/,
  workflows/, docs/) so hosts with limited context load only what they need.
- Unknown compatibility is never filled in by assumption; validate each row
  on a real host and update this table.
