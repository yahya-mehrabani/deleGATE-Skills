# DeleGATE Consolidation Assessment (Phase 0)

**Branch:** `integration/consolidated-implementation`
**Status:** Evidence-based assessment, no source modifications performed.
**Method:** All seven implementation branches were fetched, checked out locally,
inspected file-by-file, and their automated test suites were executed in this
environment. Test results below are actual observed results, not claims taken
from branch documentation or the prior audit package.

## 1. Observed repository state

- `main` (0cf0364) contains only `README.md` and `LICENSE` — an empty
  integration target as expected.
- Every implementation branch carries a single implementation commit on top of
  a shared initial commit (`9bcd308`), except `chatgpt` which branches from
  `main`'s initial commit (`0cf0364`). No branch shares implementation code
  with another; they are fully independent implementations.
- Source branches were not modified during this assessment.

## 2. Branch-by-branch evidence

### 2.1 `vibe-code` — primary structural base

**Observed:** 43 Python modules, ~8,100 LOC under
`.agents/skills/delegate/scripts/dgate/`, plus a complete Skill package
(SKILL.md, core/*.md, roles, profiles, schemas, examples, runtime and adapter
docs). Tests at repo-root `tests/`.

**Verified test results:** `123 passed` in 22s (unit suites); `20 skipped`
(live provider/Herdr tests correctly skip without real CLIs).

**Observed strengths (verified against source):**

- Modular `dgate` package with clean separation: `adapters/` (base + claude,
  codex, gemini, opencode, antigravity, mock), `runtimes/` (contract, headless,
  herdr, selection), `orchestrator.py`, `state.py` (atomic writes + flock),
  `procman.py` (process identity via PID start-time), `config.py`,
  `security.py` (env allowlist + denylist, secret redaction), `worktree.py`,
  `results.py`, `recovery.py`, `roles.py`, `cli.py`, `yamlmini.py`.
- Dependency-aware scheduling with global `max_parallel` and per-agent
  concurrency limits; multiple instances of the same agent supported.
- Execution-scoped worktrees with diff collection, guarded integration, and
  collision checks (`worktree.py:_dirty_collision`).
- Result validation, verification recording, redundancy comparison
  (`results.py`), conservative recovery (`recovery.py`).
- Complete, high-quality SKILL.md with non-negotiable rules matching the spec.

**Verified defects:**

1. **Fail-open agent authorization.** `orchestrator.py:_check_agent_authorization`
   and `_authorized_installed_agents` use `if allow and ...` — an absent or
   empty allowlist authorizes every installed agent. Violates "installation
   does not imply authorization" (spec 2.5, 7.1).
2. **Adjudication is a flag, not a decision.** The orchestrator only sets
   `verification_status = "adjudication_required"` and emits an event; nothing
   records a selected execution, rationale, decision, or evidence.
3. **Approvals are not bound to an immutable plan hash.** `approve()` flips
   `awaiting_approval` without recomputing or comparing a plan hash; a material
   plan modification after approval is not detected.
4. **Unsafe Herdr shell boundary.** `runtimes/herdr.py` executes user-supplied
   command templates through `sh -c` with `.format()` substitution — shell
   interpolation of configurable strings; the lifecycle is also disconnected
   from the process manager (start returns metadata, poll shells out).
5. **Run-level budget enforcement is partial.** `max_parallel` and per-execution
   timeouts exist, but the run-duration budget only logs a warning in `wait()`;
   no output/artifact size caps are enforced by the scheduler.
6. **POSIX-only locking** (`fcntl`) — acceptable if the platform matrix says so;
   must be declared, not assumed.

### 2.2 `zed` — planning, CLI, and adjudication reference

**Observed:** 47 Python modules, ~8,900 LOC (`delegatelib`), 24-command CLI
(`plan`, `approve`, `adjudicate`, `integrate`, `resume`, `restart`, `abandon`,
`inspect`, `events`, `artifacts`, `worktree-diff`, ...), docs/ tree, tests
inside the skill package.

**Verified test results:** `100 passed, 29 skipped` in 14s.

**Verified strengths:**

- `cmd_plan` computes a canonical `plan_hash` over the task graph, classifies
  risk with reasons, and persists `plan.json`.
- `cmd_approve` records operation + `plan_hash`; the scheduler's
  `_check_plan_approval` **recomputes the hash and requires a matching
  approval** — the correct hash-binding design (one of the two fixes vibe-code
  needs).
- `cmd_adjudicate` persists a real decision record: winner execution, rationale,
  decided_by, decided_at, and the full comparison payload — exactly the
  contract vibe-code lacks.
- State machine includes a `lost` state meaning "outcome unknown; only explicit
  reconciliation may close it" — the correct ambiguous-execution model.
- Separate `events`, `locking`, `paths`, `prompt`, `report`, `verification`
  modules.

**Verified defects (confirmed in source):**

- Authorization fail-open in `eligible_agents_for` (audit A-01 confirmed).
- `require_plan_approval: auto` returns early and skips the gate (audit A-02
  confirmed: `if rpa is False or rpa == "auto": return`).
- The scheduler **rejects Herdr outright** (audit A-03 confirmed — scheduler
  refuses `herdr` with a diagnostic; no runtime-connected Herdr execution).
- Worktree scope generated before Execution ID exists (audit A-04 confirmed).

### 2.3 `chatgpt` — security and configuration reference

**Observed:** 26 Python modules, ~4,600 LOC (`delegate_lib`), single test file.

**Verified test results:** `52 passed` in 3.4s.

**Verified strengths:**

- `security.py`: allowlist-only environment builder, multi-pattern secret
  redaction, `safe_artifact_path` with resolve+containment (traversal-proof),
  `require_trusted_repository`, `require_operation_approval` (exact-operation),
  trust labeling helper.
- `config.py`: full validation (rejects `recursion.enabled: true` outright —
  nested delegation safeguards not implemented), conservative defaults
  including `max_run_seconds`, `max_output_bytes`, `max_artifact_bytes`,
  `per_agent_parallel`.
- `process.py`: PID identity via `/proc` start ticks, `pid_reused` detection,
  explicit `identity_verified: False` + `unknown` when the platform cannot
  verify.
- Clean runtime selector and fail-closed Herdr stub (refuses rather than
  faking).

**Verified weaknesses:** Herdr intentionally refuses (no real implementation);
no live provider certification; smaller orchestration surface than vibe-code.

### 2.4 `claude-extra` — supervisor and lifecycle reference

**Observed:** 27 Python modules, ~4,400 LOC, `supervisor.py` runs exactly one
execution start-to-verified-record outliving the orchestrator; `store.py` has a
strong transition table incl. `lost`.

**Verified test results:** `25 failed, 4 passed`. The shipped test fixtures use
`profiles`/`roles` while the CLI schema validator requires `profile`/`role`
(singular) and rejects unknown fields — **the branch's own tests are
inconsistent with its own schema validation**. This independently confirms the
task guidance: reuse design ideas (detached per-execution supervisor,
transition tables) but do not copy code and do not trust its test claims.

### 2.5 `gemini` — adapter and Herdr lifecycle reference

**Observed:** 21 Python modules, ~5,400 LOC, JSON adapter descriptors, evals/,
shell entry scripts, `selftest.py`.

**Verified test results:** `selftest.py` — **all checks passed** in this
environment (including orphan detection, restart refusal/OK paths, untrusted
repo role rejection, report/cleanup). This is stronger than the prior audit's
unverified-tests caveat suggested; the pytest-able concurrency suites the audit
flagged do not exist in the shipped tree, so that risk is retired for the
shipped code but remains for any ported design.

**Verified strengths:**

- `runtimes/herdr.py` is the strongest Herdr reference: argv-array subprocess
  only (refuses bare `herdr` to avoid the interactive TUI), explicit opt-in +
  `HERDR_ENV=1` enforced at **every** control boundary, real pane/workspace IDs
  parsed from command output (refuses to invent IDs), `--no-focus` submission,
  layout-aware split direction, `submission_uncertain` flag distinguishing
  "timeout/error" from "prompt not delivered", cleanup that refuses to close
  panes without `HERDR_ENV=1` and approval.
- JSON adapter descriptors with `herdr_kind`, version probing, auth checks,
  `verified`/`verified_against_version` provenance, per-model effort mappings.

**Verified weaknesses (design-level, from audit + code reading):** worktree
integration and concurrency-test design should not be copied blindly; config
merge provenance must be re-checked before reuse.

### 2.6 `claude-medium` — selective reference only

**Observed:** 55 files; the Python implementation is a single 164-line CLI +
selftest (selftest passes). Monolithic; no scheduler surface. Useful only for
`roles/_base.md` composition pattern and workflows/*.md ideas.

### 2.7 `vibe-work` — selective reference only

**Observed:** 34 files, shell library (`.sh.txt` staged sources), no
dependency-aware scheduler, no recovery, runtime selection silently executes
through headless. Confirms "selective ideas only" guidance; nothing in its
execution core is safe to port. The `yaml2json.awk` idea (dependency-free YAML
subset parsing) is already better served by vibe-code's `yamlmini.py`.

## 3. Prior-audit package cross-check

The uploaded audit package maps A=zed, B=chatgpt, C=vibe-code, D=vibe-work,
E=claude(-medium), F=gemini. Its findings that I re-verified against shipped
code all reproduce (fail-open auth in vibe-code/zed, `sh -c` Herdr templates in
vibe-code, zed scheduler Herdr rejection, zed auto-approval bypass, chatgpt
fail-closed stubs). Two audit claims were updated by this assessment:
claude-extra (not covered by the audit package) has broken self-consistency
between tests and schema, and gemini's shipped selftest passes fully.

**Decision conflict noted:** the prior audit recommends chatgpt as the base;
the approved task guidance mandates vibe-code as the primary structural
foundation with chatgpt's security ideas preferred. The task guidance is
authoritative and is also engineering-sound: vibe-code has the broadest
verified test suite (123 passing), the most complete orchestration, and its
weaknesses are enumerable and fixable. Adopted decision: **vibe-code skeleton +
chatgpt security/config contracts + zed planning/adjudication/CLI contracts +
gemini Herdr lifecycle + claude-extra supervisor concept**, with the specific
fixes enumerated in section 5.

## 4. Target architecture

Layout (skill self-contained and portable):

```
.agents/
├── delegate.yaml                      # example config (shipped under examples/)
└── skills/delegate/
    ├── SKILL.md                       # entry point (from vibe-code, updated)
    ├── core/*.md                      # orchestration/planning/evaluation docs
    ├── roles/*.md  profiles/*.md      # from vibe-code (verified quality)
    ├── runtimes/*.md                  # runtime contract + headless + herdr docs
    ├── agents/adapter-contract.md + adapters/
    ├── schemas/*.json                 # versioned JSON schemas
    ├── examples/*.yaml
    ├── docs/*.md                      # architecture, config, CLI, security, state,
    │                                  # testing, limitations, consolidation record
    ├── scripts/delegate               # CLI entry
    ├── scripts/dgate/                 # consolidated Python package
    │   ├── vocabulary.py ids.py errors.py yamlmini.py
    │   ├── config.py                  # vibe-code + chatgpt provenance-aware merge
    │   ├── security.py                # vibe-code + chatgpt (traversal-proof paths,
    │   │                              #   exact-operation approval, trust labels)
    │   ├── state.py events.py locking.py   # vibe-code + zed 'lost' transitions
    │   ├── procman.py                 # process identity (vibe-code/chatgpt)
    │   ├── planning.py                # NEW: plan validation, canonical plan_hash,
    │   │                              #   risk classification (zed contract)
    │   ├── approval.py                # NEW: approvals bound to plan hash + operation
    │   ├── adjudication.py            # NEW: persisted adjudication decisions
    │   ├── adapters/                  # vibe-code adapters + conformance harness
    │   ├── runtimes/                  # contract, selection, headless, herdr
    │   │                              #   (gemini-style argv lifecycle)
    │   ├── worktree.py artifacts.py results.py verification.py recovery.py
    │   ├── orchestrator.py            # fixed authorization, budgets, adjudication
    │   ├── report.py cli.py
    └── tests/                         # inside skill for portability
```

Key architectural decisions (deltas from all sources):

1. **Authorization is fail-closed.** Discovery enumerates supported+installed
   agents; without `agents.allow`, agents are reported as `discovered` but
   never eligible; per-run explicit user authorization is recorded as an
   approval-scoped event. (Fixes vibe-code/zed defect.)
2. **Plan approval is hash-bound.** `planning.plan_hash()` canonicalizes the
   task graph; approval records carry `(operation, plan_hash)`; execution
   recomputes the hash and refuses on mismatch; any plan modification
   invalidates prior approvals. Risk-aware `auto` policy *evaluates risk* and
   requires approval when risky — it never skips the check (fixes zed A-02).
3. **Adjudication is persisted.** `adjudication.py` records decision records
   (winner execution, rationale, decided_by/at, comparison evidence) on the
   task; majority vote is metadata, never proof (zed contract, gemini ideas).
4. **Herdr is argv-only.** No user-supplied shell templates. `herdr --help`
   based, real IDs from real output, opt-in + `HERDR_ENV=1` at every boundary,
   `submission_uncertain` tracking, no-focus submission, refuse-to-invent IDs,
   refuse-to-close user panes. If the installed herdr CLI cannot be verified
   in an environment, Herdr operations fail closed with diagnostics — never
   silently fall back.
5. **Budgets enforced in the scheduler:** run deadline, per-execution deadline,
   output size cap, artifact size cap, concurrency caps; `auto` policy on
   `require_plan_approval` computes risk from the plan and gates accordingly.
6. **Platform honesty:** locking is POSIX `fcntl` + `msvcrt` fallback where
   available; where a platform cannot support a behavior it is declared
   `unknown`/unsupported rather than assumed.

## 5. Prioritized implementation plan and commit sequence

| # | Milestone (branch commit) | Content |
|---|---|---|
| 1 | `docs: add consolidation assessment and architecture decisions` | This document + reuse matrix (done) |
| 2 | `refactor: establish consolidated package structure` | dgate skeleton, vocab/ids/errors/config/security/state/events/locking ported + unit tests |
| 3 | `feat: implement core execution and state contracts` | procman, worktree, artifacts, results/verification, adapters + conformance tests |
| 4 | `feat: add secure agent runtime adapters` | runtime contract, selection, headless, argv-only herdr with opt-in tests |
| 5 | `feat: implement planning and approval workflow` | planning.plan_hash, risk, approval binding, orchestrator scheduling + budgets |
| 6 | `feat: implement adjudication and result verification` | persisted adjudication, integration gate |
| 7 | `feat: implement recovery and worktree integration` | reconciliation, resume/restart/inspect, cleanup safety |
| 8 | `test: add orchestration and security regression coverage` | adversarial security tests, end-to-end mock runs |
| 9 | `docs: complete usage and architecture documentation` | full docs set + consolidation traceability record |
| 10 | merge to `main` (non-destructive), push, verify remote | final delivery |

## 6. Unresolved questions and honest limitations

- No real provider CLIs (claude/codex/opencode/gemini/agy) or herdr binary exist
  in this environment; live tests are skipped and their outcomes will be
  reported as *not verified* rather than assumed.
- Cost budgets cannot be enforced honestly (no provider usage data) — reported
  as estimate-only, per spec.
- Windows/macOS behavior is not testable here; the compatibility matrix will
  state POSIX-verified, others unknown.
