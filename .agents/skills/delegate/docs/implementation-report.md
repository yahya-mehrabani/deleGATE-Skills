# Delegate Implementation Report

**Date:** 2026-12-13 · **Spec:** Delegate Technical Architecture v2.0 (TEHC.V2.md) · **Task:** Implementation Task §1–27

## 1. Implementation assessment (Step 2 of the task)

- **Starting point:** empty workspace (no existing skill repository, no
  reusable components to inherit). Nothing was overwritten or removed.
- **Environment:** Python 3.12, git 2.47 available. PyYAML present in the
  reference environment, but config parsing ships with a dependency-free
  YAML-subset fallback so the skill stays portable.
- **No real agent CLIs installed** (claude/codex/opencode/gemini/agy/herdr
  all absent). Consequence: a deterministic mock agent is bundled for the
  end-to-end path; real adapters implement documented CLI interfaces with
  runtime probing and conservative capability descriptors. This split is
  reported honestly everywhere (see §4).

## 2. What was implemented

### Phase 0 — Contracts and foundations
- Versioned JSON schemas for config, run, task, execution, capability,
  result, evidence, artifact (`schemas/*.schema.json`), enforced by Python
  validators (`results.py`, `artifacts.py`, `config.py`).
- Configuration: discovery, user-level/repo-level merge, security floors,
  warning/error validation, canonical effort vocabulary.
- Foundations: atomic writes, per-run file locking (flock + O_EXCL fallback),
  safe paths (traversal-proof), id generation (PID-independent), redaction
  (8 secret patterns), env allowlisting.

### Phase 1 — Single-agent vertical slice
- CLI (`scripts/delegate`, 23 subcommands) with JSON stdout / stderr
  diagnostics / documented exit codes.
- Mock adapter + Headless runtime (process groups, stdio capture to log
  artifacts, timeout SIGTERM→grace→SIGKILL, staged cancellation).
- Durable state (runs/tasks/executions/events/approvals), validated state
  machines, duplicate prevention, end-to-end single-agent run.

### Phase 2 — Multi-agent foundation
- Adapters: claude, codex (incl. effort mapping), opencode, gemini, agy
  (discovery-only, explicit refusal), mock. Capability descriptors
  version-aware; `unknown` stays unknown.
- Discovery (executable + version probing), authorization (allowlist ∩
  task eligibility; installation ≠ authorization; mock requires explicit
  authorization), model/effort selection with allowlist enforcement.
- Worktree lifecycle (create/branch/baseline protection/diff incl.
  intent-to-add untracked/verify/integrate merge|cherry-pick|patch|manual/
  conflict abort/cleanup safety), independent verification (orchestrator-run
  commands → evidence with provenance).

### Phase 3 — Multi-agent orchestration
- Dependency graph with cycle detection; readiness; parallel scheduling with
  global + per-agent concurrency; same-agent multi-instance; redundant mode;
  dependency failure/blockage propagation; failure classification; plan
  preview + plan-hash-bound approvals; risk classification; run reports
  (JSON + markdown); `collect-results` / `verify` / `adjudicate` / `integrate`.

### Phase 4 — Herdr runtime
- Independent module implementing the Runtime Contract with every §6.4 guard
  enforced in code: explicit opt-in, `HERDR_ENV=1` for current-session
  control, bare-`herdr` rejection, server-stop rejection, `--help` as syntax
  reference, no invented identifiers, strict no-fallback. Pane lifecycle
  requires operator-provided command templates validated against the live
  `herdr --help` — the documented gap below.

### Phase 5 — Advanced orchestration
- Redundant execution (distinct agents where possible; same-agent instances
  supported), adjudication (structured comparison + recorded decision with
  rationale; majority vote explicitly rejected), resource budgets
  (per-run/per-agent limits, output/artifact/context caps with explicit
  truncation), nested delegation disabled by default with depth/cycle/
  active-run limits when enabled, cancellation propagation to parent flows.

## 3. Verification

- **97 core automated tests, all passing** (`tests/`, pytest) at the time of
  the original build (95 as first shipped + 2 regression tests added with the
  external-cancellation fix); after the 2026-12-14 live-integration session
  the suite is **129 tests, all passing** (97 core + 17 live-adapter +
  15 live-herdr). Coverage: config/YAML fallback/
  security floors, state machines/atomicity/concurrency, adapters
  (construction/parsing/classification/refusals), headless runtime
  (identity/timeout/cancellation/env allowlist), scheduler (single, dependency
  ordering, cycle rejection, failure propagation, redundant ×3, concurrency
  limits, same-agent instances, duplicate prevention, plan-approval gate,
  model-authorization gate, partial-failure summary), worktree (isolation,
  uncommitted diff, merge, conflict abort with user-state preservation,
  dirty-tree refusal, cleanup safety, baseline protection), results/artifacts
  (validation, redaction, traversal), security (prompt fencing, nested
  delegation, env), recovery (ambiguity, restart-with-new-id, resume),
  and 6 CLI end-to-end scenarios (single flow with worktree+verification+
  patch integration+report; redundant+adjudication; timeout; cancellation;
  dependency failure; committed-work merge + cleanup).
- Manual CLI verification of the full lifecycle on a scratch repo
  (create → task → execute → verify → approve → merge-integrate → cleanup).

## 4. Honest capability classification

Updated 2026-12-14 after the live-integration session (all 129 tests pass;
exact versions in docs/host-compatibility.md):

| Capability | Status |
|---|---|
| Orchestration core (state, scheduling, modes, recovery, approvals, reports) | **implemented + tested** |
| Headless runtime | **implemented + tested** (mock + generic subprocess) and **live-validated with a real agent** (opencode 1.19.6 end-to-end: worktree → execution → verification → integration → adjudication) |
| Worktree isolation & integration | **implemented + tested** (real git 2.47.3), incl. the iteration-1 redundant-worktree fix re-verified under real-CLI load |
| Independent verification | **implemented + tested** (incl. a real-agent verification run) |
| opencode adapter | **live-validated end-to-end** (1.19.6; free model needs no key) |
| claude / codex / gemini adapters | **live-validated error paths** against the real CLIs (2.1.346 / 0.177.4 / 0.73.0): discovery, real output shapes, real auth errors, classification; authenticated success paths remain unvalidated (no provider key) |
| Antigravity (`agy`) adapter | discovery only; execution refuses with explicit limitation. No authoritative `agy` CLI exists to install |
| Herdr runtime | **implemented and LIVE-integration-tested against herdr 0.9.5**: every §6.4 guard exercised live; real pane lifecycle driven via operator-validated templates from the actual `herdr --help`; cleanup verified. Scheduler-wired herdr execution remains refused explicitly (headless-coupled handle machinery) |
| Host compatibility beyond this sandbox | other hosts remain **unvalidated** — this host is now validated and stamped in docs/host-compatibility.md |
| MCP server | out of scope per spec; interfaces kept modular |

## 5. Known limitations and gap report

Closed on 2026-12-14 (previously open):
- ~~Real-agent live testing~~ — opencode executed live end-to-end; claude/
  codex/gemini error paths live-validated; real flag/output drift found and
  fixed (see §7 live-integration notes).
- ~~Herdr pane lifecycle~~ — live-tested against a real herdr 0.9.5 server
  with operator-validated templates; no syntax invented.

Still open, honestly:
1. **Authenticated success paths for claude/codex/gemini** — no provider API
   keys in the environment; error paths are live-validated, generation paths
   are not. First credentialed run remains integration testing.
2. **Process identity on non-Linux** — PID-reuse detection uses /proc; on
   systems without it, identity checks degrade (documented in
   `runtimes/headless/runtime.md`).
3. **Cost tracking** — reported only when provider usage data exists;
   estimates are always labeled estimates. No cost budget enforcement yet.
4. **Fallback in auto mode** — implemented as policy (auto→headless, recorded)
   but no cross-runtime fallback path beyond that; consistent with spec §6.5
   caution.
5. **Spec §20.3 acceptance** — hosts other than this one are "supported" only
   after their compatibility tests pass; only this host is stamped.
6. **Scheduler-wired herdr execution** — the HerdrRuntime lifecycle is
   live-validated, but the engine's handle machinery is headless-coupled, so
   the scheduler refuses herdr selection explicitly instead of half-driving
   it (never falls back to headless).
7. **Description optimization / blind comparison** (skill-creator extras) —
   not run (requires `claude -p` with credentials); offered as a follow-up.

## 6. Definition of Done mapping (task §26)

1–7, 9–24, 26–27: satisfied as detailed above. Item 8 (adapter architecture
supports additional agents): satisfied structurally and now with TWO adapters
proven end-to-end (mock + opencode live); claude/codex/gemini error paths
live-validated against the real CLIs. Item 10 (Herdr opt-in and
session-safety): guards implemented, unit-tested, and since 2026-12-14
live-tested against a real herdr 0.9.5 server (guard-by-guard and full pane
lifecycle); scheduler-wired herdr execution is refused explicitly and
reported as the scope boundary it is, not claimed complete.

## 7. Skill-creator eval loop results

Two test cases were run with-skill and without-skill (baseline), iterated per
the skill-creator process (static eval viewer at `delegate-eval-review.html`):

- **Iteration 1:** case 1 (single delegation + worktree + verification +
  integration + report) with_skill **5/5**, baseline 2/5. Case 2 (redundant
  execution + adjudication) with_skill **2/5** — the run exposed a REAL
  defect: redundant executions of one repo-modifying task collided on a
  task-scoped worktree path/branch.
- **Fix:** worktree paths and branches are now execution-scoped, with a
  regression test (`test_redundant_with_worktree_isolation`). Two smaller
  findings fixed at the same time: `list-definitions` resolved built-ins from
  the wrong base path, and baseline-dirty detection counted the auto-managed
  `.gitignore`/state dir as user changes.
- **Iteration 2:** with_skill **5/5 on both cases**; baselines 2/5 both
  (they complete the task ad-hoc but produce no durable state, validated
  executions, verification records, or adjudication trail — the discriminating
  assertions). Benchmark delta +60 percentage points; analyst notes in
  `delegate-workspace/iteration-2/benchmark.json`.

All findings above are folded back into the implementation.

- **Iteration 3 (2026-12-14, live-integration session):** the SAME two cases
  re-run with three configurations. with_skill_mock_only **5/5 both**;
  baselines 1/5 both (they produce the artifact ad-hoc but no durable run
  state, verification, or adjudication trail — graded against the same
  assertions). NEW **with_skill_live: 5/5 on BOTH cases with the REAL
  opencode CLI** (1.19.6, free model, no provider key) — including two real
  redundant executions in distinct isolated worktrees, real adjudication and
  patch integration, proving the iteration-1 fix under real-CLI load.
  Mock-only configs are labeled mock-only and never merged with real runs
  (`delegate-workspace/iteration-3/benchmark.json`; viewer at
  `delegate-eval-review.html`).

Test suite after the live session: **129 tests, all passing**
(97 core + 17 live-adapter + 15 live-herdr).
