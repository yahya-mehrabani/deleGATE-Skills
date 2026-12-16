# Gap report — known limitations and unverified integrations

Honest accounting per the Definition of Done. The implementation environment
has no PyYAML/pytest (stdlib only) and no provider API keys; `opencode` 1.19.6
and `herdr` 0.9.5 were installed from their official installers and used for
real-CLI validation (see docs/testing.md for the ledger).

**Validated on 2026-12-14 with: opencode 1.19.6, herdr 0.9.5, git 2.47.3,
Python 3.12.14** (test suite: 143 tests, 0 failures, 0 dishonest skips; with
no agent CLIs installed the same suite runs 132 tests with 11 honest skips).

A full requirement-by-requirement conformance audit against the task brief
(§1–§27) and TECH.V2.md (§23/§24) is maintained in
[conformance-audit.md](conformance-audit.md); this gap report carries the
same UNVALIDATED items with concrete environment reasons.

## Validated against real systems

1. **OpenCode adapter (v1.2)** — validated against the real `opencode` CLI
   1.19.6: executable/version discovery, real model enumeration
   (`opencode models`), command construction, JSONL event-stream parsing,
   in-band error handling, and **real end-to-end executions** (discover →
   plan → spawn → parse → persisted result) using a free provider model
   (`tests/test_real_clis.py`). Reasoning effort stays unsupported: `--variant`
   exists but is provider-specific and failed server-side in testing.
   Non-interactive file writes require the CLI's `--auto` permission flag;
   the adapter adds it only on explicit opt-in
   (`agents.config.opencode.auto_approve: true`), never by default.
2. **Herdr LIVE session control** — validated against a real headless herdr
   0.9.5 session (`tests/test_herdr_live.py`, isolated `HERDR_CONFIG_PATH` +
   named session; the only server stopped is the one the test started):
   - live server start under the double opt-in guard; bare `herdr` (TUI) and
     `herdr server stop` never invoked (source + behavior assertions);
   - opt-in guard refuses unauthorized start **even when templates are fully
     configured** (regression found by live testing — see Bugs below);
   - `HERDR_ENV=1` guard refuses current-session control without it;
   - workspace/pane IDs taken only from real `workspace create` output;
   - `pane run` + `pane wait-output` + `pane read` capture a real marker;
   - the runtime's `start_command`/`status_command` template path executes
     against the live pane and polls back real output;
   - a **real opencode agent executed inside the live pane** and its reply
     was captured through the pane;
   - teardown: `workspace close` → `session stop` → `session delete`, with an
     explicit orphan check (session gone, server not running, no pane left).
3. **Worktree lifecycle under a real agent** — a real opencode execution
   modified a repo inside an execution-scoped worktree: real branch creation,
   isolation from the main tree, diff collection (marker verified in the
   patch), patch integration into the main tree, and worktree cleanup.
4. **Redundant + worktree under real CLI load** — TWO real opencode
   executions of ONE repo-modifying task ran **concurrently** (time-interval
   overlap asserted) in two execution-scoped worktrees, both modifying the
   same file (`NOTES.md`): distinct worktree paths and branches (each
   containing its own execution ID), no cross-contamination, no leakage into
   the main tree, both diffs collectible, and integration picked a clean
   winner with the change applied exactly once. Honest caveat: both instances
   are the SAME agent (opencode free model), so the adjudication-independence
   caveat from `core/conflict-resolution.md` still applies.

## Implemented but not integration-tested

1. **Agent adapters: claude, codex, gemini, antigravity** — command shapes
   follow each tool's documented CLI behavior; none was executed against an
   installed CLI (CLIs absent and no provider credentials available in this
   environment). Model lists for these adapters are unverified and several
   capabilities are deliberately `unknown`.
2. **Provider credentials** — no `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` /
   Gemini key was available, so authenticated-model execution for claude and
   codex stays unvalidated. OpenCode was exercised via its free provider
   models, which require no key.
3. **Herdr with a coding agent driven through the runtime contract in a
   user-owned session** — the live validation ran in an isolated test-owned
   session; driving panes in a session the user is actively using (focus,
   user-owned workspaces) remains unvalidated by design.
4. **Cross-process exit-code observation** — a headless child's true exit code
   is observable only by the process that spawned it. Cross-process polls
   classify from captured output and process identity. Recovery from a
   separate CLI invocation may therefore finalize from output rather than the
   exit code (documented in state-and-recovery.md).
5. **Host compatibility** — the matrix in host-compatibility.md remains
   "To validate — unknown"; no target host (Claude Code, Codex CLI,
   Antigravity) ran this skill in the implementation environment.

## Conformance-audit round (2026-12-14)

A final audit against the task brief and TECH.V2.md §23/§24 produced these
fixes (all with tests):

1. **§17.2 Run-report fields were incomplete** — `report` now emits the full
   set (original request, plan, task graph, agent assignments, runtime
   assignments, completed tasks, failed/blocked tasks, verification results,
   integration outcomes, conflicts, artifacts, resource usage, and the
   separate verification records), derived from tasks/executions/events
   (`scripts/dgate/cli.py::_report_sections`). Tests:
   `tests/test_reporting.py` (all 13 fields, verification records,
   integration outcomes, conflicts, failed-task listing).
2. **Integration outcomes and conflicts were never recorded as events** —
   `worktree integrate` now records `integration_performed` and
   `integration_conflict` events, so the report and the event log carry the
   real integration outcome (tested with a real patch-conflict scenario).
3. **Cancellation outcomes could be non-canonical** — outcomes are now
   clamped to the §16.2 vocabulary (`requested`, `accepted`,
   `termination_initiated`, `terminated`, `unknown`), with requested/accepted
   flags and a `cancellation_accepted` event
   (`scripts/dgate/orchestrator.py::_canonical_cancellation`). Tests:
   `tests/test_orchestration.py::TestCancellationOutcomes` (live cancel of a
   hanging execution; interrupted-run resume marks the orphan failed instead
   of auto-retrying).

The audit's E2E evidence: a real opencode execution driven through the CLI
(`create-run → execute → collect-diff → integrate → verify-result →
cleanup → report`) produced a Run report containing every §17.2 field.

## Bugs found by live validation (fixed, with regression tests)

1. **Herdr opt-in guard did not raise** — `HerdrRuntime.requirements_error`
   built the AuthorizationError but returned it instead of raising, and also
   raised unconditionally once fixed (empty message when authorized). An
   unauthorized herdr start with fully configured templates could have
   bypassed the opt-in guard. Fixed (`runtimes/herdr.py`); regression tests in
   `tests/test_runtimes.py::TestHerdrSafety` (mock) and
   `tests/test_herdr_live.py::TestHerdrLiveGuards.test07` (live).
2. **Redundant executions of one repo-modifying task collided on a
   task-scoped worktree path/branch** (`delegate/<run>/<task>`) — the
   iteration-1 blocking defect. Worktree paths and branches are now
   execution-scoped (`delegate/<run>/<task>/<exec>`); regression tests:
   `tests/test_orchestration.py::test_redundant_with_worktree_isolation`
   (mock) and the real-CLI concurrent redundant test in
   `tests/test_real_clis.py::TestRealOpenCodeRedundantWorktree`.

## Test-ledger distinctions

- **Real provider integration**: `tests/test_real_clis.py` runs against the
  installed `opencode` CLI 1.19.6 and its live provider, including real
  end-to-end, worktree, and redundant-concurrent executions. Skips honestly
  when the CLI is absent.
- **Real herdr session integration**: `tests/test_herdr_live.py` starts a
  real headless herdr session and drives real panes (guards, templates,
  capture, teardown, orphan check), including a real opencode run inside a
  pane. Skips honestly when herdr is absent or a session cannot start.
- The E2E demonstration (docs/e2e-demo.md) uses the **mock agent**; it is a
  real end-to-end exercise of the execution layer (real processes, real git
  worktrees, real state) but **not** a real provider integration. The
  conformance audit additionally ran a real-opencode E2E through the CLI and
  asserted every §17.2 Run-report field (see conformance-audit.md).
- Adapter output parsing for claude/codex/gemini/antigravity uses
  captured-output fixtures.
- Herdr runtime start/poll/cancel unit tests use mocked command output; the
  live coverage lives in `tests/test_herdr_live.py`.

## Scope notes

- The YAML parser is a subset (maps, block sequences, inline lists, quoted
  strings, literal blocks). Anchors/aliases are rejected rather than
  interpreted; use `.agents/delegate.json` for anything the subset cannot
  express.
- Cost budgets (`limits.cost_budget`) are config + reporting hooks; there is
  no billing integration, so any cost figure is an estimate.
- Blocked-state detection in the headless runtime is `unsupported` (reported
  honestly in capabilities).
- `auto` runtime falls back only between authorized runtimes and records the
  fallback; strict modes never fall back (enforced and tested).
- Some free OpenCode models return server-side `UnknownError`; the adapter
  reports this as a limitation rather than guaranteeing model availability.
