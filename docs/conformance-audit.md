# Conformance audit — traceability matrix

Final end-to-end audit of the `delegate` implementation against the two
authoritative sources:

- **SOURCE 1** — "Implementation Task: Build the `delegate` Multi-Agent
  Orchestration Skill" (task brief, 27 sections; Definition of Done §26).
- **SOURCE 2** — TECH.V2.md, Technical Architecture & Design Specification v2.0
  (25 sections; Acceptance Criteria §23, Final Architectural Decisions §24).

Statuses: `IMPLEMENTED + TESTED` (code + test, real where real-world),
`IMPLEMENTED + NOT TESTED`, `PARTIAL`, `MISSING`, `UNVALIDATED` (implemented
but not exercisable here, with concrete reason), `N/A BY SPEC`.

**Validated on 2026-12-14 with: opencode 1.19.6, herdr 0.9.5, git 2.47.3,
Python 3.12.14** (suite: 143 tests, 0 failures, real-CLI mode 0 skips; CI mode
132 + 11 honest skips). Sandbox-environment note: this session lost and
restored the installed CLIs once (sandbox restart); all real-CLI evidence below
was re-verified after reinstall.

Evidence pointers: `tests/<file>::<class>.<test>`; code under
`.agents/skills/delegate/scripts/dgate/`.

## SOURCE 1 — task brief, §1–§27

| § | Requirement | Status | Evidence | Gap / Action |
|---|---|---|---|---|
| 1 | Skill named `delegate`, `/delegate` entry point | IMPLEMENTED + TESTED | `SKILL.md` frontmatter; docs/cli.md; E2E via CLI | — |
| 2 | Architecture spec authoritative; mandatory decisions respected | IMPLEMENTED + TESTED | this matrix; docs/decisions.md; docs/architecture.md "Fixed architectural decisions" | — |
| 3 | Workspace discovery; reuse of existing components | IMPLEMENTED + TESTED | audit inventory; stdlib-only layer reuses no third-party code | — |
| 4.P0 | Contracts & foundations (schemas, adapter/runtime contracts, security) | IMPLEMENTED + TESTED | `dgate/{vocabulary,errors,security,results,artifacts,state}.py`; `schemas/` (11 JSON schemas); tests/test_config, test_security, test_results_roles | — |
| 4.P1 | Single-agent vertical slice end to end | IMPLEMENTED + TESTED | real: `test_real_clis.py::TestRealOpenCode.test_end_to_end_real_execution`; mock: `test_orchestration.py` | — |
| 4.P2 | Multi-agent foundation (adapters, capability discovery, worktree, verification) | IMPLEMENTED + TESTED (opencode real; claude/codex/gemini fixture) | `adapters/*.py`; `test_adapters.py` (17); `test_worktree.py`; real: `TestRealOpenCode*` | claude/codex/gemini execution UNVALIDATED (no provider keys / CLIs absent) |
| 4.P3 | Multi-agent orchestration (graphs, parallel, retry, recovery, approvals, adjudication) | IMPLEMENTED + TESTED | `orchestrator.py`; `test_orchestration.py` (20); `test_reporting.py` conflicts | — |
| 4.P4 | Herdr runtime per §6.4 | IMPLEMENTED + TESTED | `runtimes/herdr.py`; `test_runtimes.py` guards; `test_herdr_live.py` (12, live 0.9.5 session) | — |
| 4.P5 | Advanced orchestration (redundant, adjudication, budgets, nested) | PARTIAL | redundant+adjudication: `test_real_clis.py::TestRealOpenCodeRedundantWorktree`, `results.compare_results`; nested: `test_orchestration.py::TestNestedDelegation`; budgets: config only | resource/cost budgets are config-validated but not enforced (see §18 below) |
| 5.1–5.11 | Skill responsibilities 1–11 (understand→estimate/plan) | IMPLEMENTED + TESTED | `SKILL.md` workflow 1–3; `core/planning.md`; `orchestrator.validate_plan`; plan approval policy `plan_approval_required` | — |
| 5.12–5.15 | Present plan / coordinate / monitor / handle failures | IMPLEMENTED + TESTED | `cli.py` approve/execute/poll/cancel; `test_orchestration.py::test_high_risk_requires_plan_approval`; blocked-task events | — |
| 5.16–5.20 | Evaluate / verify / resolve conflicts / integrate / final report | IMPLEMENTED + TESTED | `cli.py` collect-results/verify-result/worktree integrate/report; `test_reporting.py` (all spec 17.2 fields); real patch integration E2E | — |
| 6 | Execution layer owns deterministic operations (discovery, spawning, scheduling, state, worktrees, timeouts, cancellation, recovery, artifacts, validation, reconciliation) | IMPLEMENTED + TESTED | `dgate/` modules (adapters/base, procman, orchestrator, state, worktree, recovery, artifacts, results); SKILL.md rule 1 forbids ad-hoc shell for these | — |
| 7 | Adapter contract (id, discovery, version, auth, capabilities, models, efforts, command, prompt, parsing, status, errors, cancel, runtime compat); unknown stays unknown | IMPLEMENTED + TESTED | `adapters/base.py`; `test_adapters.py`; real version/capability discovery vs opencode 1.19.6; antigravity refuses to invent CLI (`test_adapters.py` antigravity refusal) | — |
| 8 | 8 roles + 11 profiles; independent; multi-role/multi-profile; user overrides at `.agents/delegate/{roles,profiles}`; override without touching built-ins; trust policy; composition order 1–5 | IMPLEMENTED + TESTED | `roles/` (8), `profiles/` (11); `roles.py::DefinitionLibrary`; `test_results_roles.py::test_builtin_roles_exist, test_prompt_composition_order, test_user_override_takes_precedence, test_untrusted_repo_definition_flagged, test_multiple_roles_composable`; docs/roles-and-profiles.md | — |
| 9 | Runtimes auto/headless/herdr; shared contract; strict never falls back; auto may (recorded); headless independent | IMPLEMENTED + TESTED | `runtimes/{base,selection,headless,herdr}.py`; `test_runtimes.py` (incl. strict no-fallback + auto fallback recording); `runtime_fallback_from` recorded | — |
| 10 | Config `.agents/delegate.yaml`; defaults when absent; semantics (allow=authorization, config=configuration, isolation worktree/shared, default_mode auto/single/parallel); validation; repo cannot weaken user security | IMPLEMENTED + TESTED | `config.py` (defaults, layered merge, `_STRICTEST_*` floor); `test_config.py` (17); `examples/` (8 samples) | — |
| 11 | Modes single/parallel/auto/redundant; dependency-aware graph; concurrency global+per-agent; same-agent instances; redundant independence; compare + adjudicate ≠ majority | IMPLEMENTED + TESTED | `orchestrator._schedule_pass/_plan_task_executions`; `test_orchestration.py` (parallel, per-agent limits, redundant, dependency order); real concurrent redundant same-file: `TestRealOpenCodeRedundantWorktree`; docs/orchestration-modes.md | — |
| 12 | Plan preview with 13 fields; approval operation-specific; configurable policy; estimates never presented as actuals | IMPLEMENTED + TESTED | `orchestrator.plan_approval_required` (risk/redundant/fan-out/shared triggers); approval records scoped per operation (`test_approval_is_operation_specific`); plan carried in manifest; no cost estimates emitted anywhere (no fake numbers) | — |
| 13 | Durable state layout; JSON/JSONL; atomic writes; locking; append events; schema validation; validated transitions; unique IDs; resume/restart/cancel/abandon/inspect; inspect-before-retry; new Execution ID per attempt | IMPLEMENTED + TESTED | `state.py` (RunLock, atomic_write, transitions); layout incl. approvals/artifacts/results; `test_state.py` (13); `recovery.py` (5 modes; ambiguous never auto-retried: `test_ambiguous_not_automatically_retried`); `restart_task` issues new IDs | — |
| 14 | Versioned Result contract fields; verification separate; artifact metadata; path-traversal prevention; reject invalid results | IMPLEMENTED + TESTED | `results.py::build_result/validate_result_or_raise` (schema_version 1.0, all fields); verification records separate (`test_verification_separate_from_result`); `security.py` path checks (`test_traversal_rejected` etc.); invalid results rejected (`test_invalid_result_not_accepted`) | — |
| 15 | Worktree lifecycle 10 stages; one worktree per modifying task; execution-scoped paths/branches; 4 integration strategies; preserve user mods; not a sandbox | IMPLEMENTED + TESTED | `worktree.py` (inspect/baseline/dirty-protection/create/collect-diff incl. intent-to-add/integrate merge\|cherry-pick\|patch\|manual/conflict abort/cleanup refusal); `test_worktree.py` (8); real-CLI worktree + concurrent redundant same-file: `TestRealOpenCodeWorktree`, `TestRealOpenCodeRedundantWorktree`; SKILL.md rule 8 | — |
| 16 | Trust boundaries (repo files/config, agent outputs, logs, research, artifacts untrusted); env allowlist; redaction; destructive approval; no silent bypass; worktree ≠ sandbox | IMPLEMENTED + TESTED | `security.py` (allowlist, secret-shape denylist, redaction, untrusted_block); `test_security.py` (11); integrate/cleanup approval gates (`test_merge_requires_confirmation_when_policy_demands`, cleanup refuses non-terminal); SKILL.md rules 5, 8, 10 | — |
| 17 | Timeout/cancel/retry/failure classes; 5 cancellation outcomes; partial failure isolation | IMPLEMENTED + TESTED | `procman.py` (SIGTERM→SIGKILL, identity, 5-state outcomes); `vocabulary.CANCELLATION_OUTCOMES`; canonical clamping + accepted/requested flags (`orchestrator._canonical_cancellation`); `test_orchestration.py::TestCancellationOutcomes`; failure classes `vocabulary.FAILURE_CLASSES` (12) | — |
| 18 | Structured context transfer only; budgets; nested delegation disabled by default with 6 controls | PARTIAL | context transfer: composed prompts carry task/evidence references, never raw transcripts (roles.py; docs/advanced-configuration.md); nested: depth check + parent_run_id + cycle-safe depth (`TestNestedDelegation`); budgets: `limits.*` validated + documented | budget **enforcement** (max_run_seconds, cost_budget accounting, descendant concurrency) not implemented — documented as config-level; honest PARTIAL |
| 19 | Execution metadata fields; Run report fields; traceability | IMPLEMENTED + TESTED | `state.make_execution` (25+ metadata fields incl. adapter/cli version, selection_reason, working_dir, worktree, durations); `cli.cmd_report` emits all §17.2 fields; `test_reporting.py` | — |
| 20 | Host compatibility assessed; unknown stays unknown; supported only after tests pass | UNVALIDATED (by design) | docs/host-compatibility.md matrix rows "To validate — unknown"; no target host ran the skill in this environment | requires real Claude Code / Codex / Antigravity host runs |
| 21 | Test categories (contracts/config/adapters/runtime/orchestration/state-recovery/worktree/security/end-to-end) | IMPLEMENTED + TESTED | `tests/` (11 modules, 143 tests) mapped in docs/testing.md table | — |
| 22 | 15 doc topics + 8 sample configs; implemented vs partial vs planned distinction | IMPLEMENTED + TESTED | docs/ (18 files incl. roles-and-profiles.md, orchestration-modes.md, conformance-audit.md); `examples/` (8); gap-report + testing ledger separate real/mocked/unvalidated | — |
| 25 | Scope restrictions honored | IMPLEMENTED + TESTED | no global packages (npm --prefix ~/.local only), no shell/system config changes, no credential access, no security weakening (all tests pass with the security floor intact) | — |
| 26 | Definition of Done 1–27 | see verdict | gap-report.md; this matrix | satisfied or satisfied-with-documented-gaps; none missing |

## SOURCE 2 — §23 acceptance criteria and §24 decisions

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 23.1 | Skill + deterministic layer split; Skill owns reasoning, layer owns mechanics | IMPLEMENTED + TESTED | SKILL.md rule 1; dgate modules; all orchestration tests |
| 23.2 | Headless fully usable without Herdr and vice versa | IMPLEMENTED + TESTED | `test_runtimes.py` headless lifecycle with real processes; `test_herdr_live.py` never touches headless; registry independence |
| 23.3 | Default runtime auto; strict never falls back; Herdr double opt-in (authorized + HERDR_ENV=1 for current session) | IMPLEMENTED + TESTED | `runtimes/selection.py`; `test_runtimes.py` strict/auto tests; herdr guards incl. live refusal without HERDR_ENV |
| 23.4 | Installation ≠ authorization; discovery default all supported+installed | IMPLEMENTED + TESTED | `_authorized_installed_agents` (mock never discoverable); `test_orchestration.py` authorization tests; `test_config.py` allowlist rules |
| 23.5 | Model/effort validated against adapter + config capabilities; unknown stays unknown | IMPLEMENTED + TESTED | `adapters.base.validate_request` (effort errors, model warnings); `config._validate_agent_models` (per-model efforts, canonical vocabulary); real `opencode models` enumeration |
| 23.6 | Multiple instances of same agent; execution-scoped isolation | IMPLEMENTED + TESTED | `ids` execution IDs fixed before worktree creation; `TestRealOpenCodeRedundantWorktree` (2 concurrent real executions, same task, same file, distinct paths/branches) |
| 23.7 | Redundant execution independent; adjudication considers evidence/verification, never majority alone | IMPLEMENTED + TESTED | distinct worktrees per redundant execution; `results.compare_results` note; `core/conflict-resolution.md`; adjudication_required events + report conflicts |
| 23.8 | Worktree default for modifying tasks; baseline protection; explicit conflict failure; integration safety | IMPLEMENTED + TESTED | `worktree.py` dirty-protection (refuses main-tree user changes: `test_existing_user_changes_protected`, real patch-conflict in `test_reporting.py::test03`); conflicts abort cleanly |
| 23.9 | Security floor mandatory: env allowlist, redaction, untrusted outputs, repo-cannot-weaken-user | IMPLEMENTED + TESTED | `config._STRICTEST_*` merge floor; `test_security.py`; `test_config.py` floor tests |

### §24 Final Architectural Decisions (every row)

| Decision | Status | Evidence |
|---|---|---|
| Primary entry point = skill `delegate` (no dedicated MCP server) | IMPLEMENTED + TESTED | SKILL.md; no MCP server code exists; `cli.py` is the deterministic interface |
| Headless + Herdr = independent runtimes over one contract | IMPLEMENTED + TESTED | `runtimes/base.py` contract; both registered independently |
| Default runtime `auto`; strict never falls back | IMPLEMENTED + TESTED | `selection.py`; tests |
| Herdr requires opt-in; current-session control requires HERDR_ENV=1 | IMPLEMENTED + TESTED | `herdr.py` guards; `test_runtimes.py`; live tests |
| Agent installation ≠ authorization; authorization ≠ configuration | IMPLEMENTED + TESTED | `agents.allow` vs `agents.config` separation; tests |
| Default discovery = all supported + installed when no allowlist | IMPLEMENTED + TESTED | `_authorized_installed_agents`; docs |
| Multiple concurrent instances per agent; adapter capability+version aware | IMPLEMENTED + TESTED | execution-scoped IDs; capability descriptors with `documented_cli`; real discovery |
| Task Profiles and Roles separate and composable | IMPLEMENTED + TESTED | roles.py; docs/roles-and-profiles.md |
| Dependency-aware orchestration, parallel, redundant, evaluation, adjudication, synthesis | IMPLEMENTED + TESTED | orchestrator; tests; real redundant |
| Persistent state independent of conversation; JSON/JSONL first | IMPLEMENTED + TESTED | state.py layout; StateStore is the only storage seam |
| Result + artifact contracts versioned; verification independent of self-report | IMPLEMENTED + TESTED | results.py; verify-result CLI; verification records |
| Git Worktree default isolation; never a security sandbox | IMPLEMENTED + TESTED | worktree.py; SKILL.md rule 8; docs |
| Recovery/cancel/timeout/duplicate-prevention/conflict-handling first-class | IMPLEMENTED + TESTED | procman/recovery/state; tests |
| Security/trust boundaries/environment restrictions/credential protection mandatory | IMPLEMENTED + TESTED | security.py; tests; redaction in state + results |
| Host compatibility: Claude Code, Codex, Antigravity supported | UNVALIDATED | adapters implemented against documented CLIs; no host/CLI available here (claude/codex CLIs absent, antigravity discovery-only by design) |

## Conformance summary

| Status | SOURCE 1 rows | SOURCE 2 rows |
|---|---|---|
| IMPLEMENTED + TESTED | 24 | 14 |
| PARTIAL | 2 (§4.P5 budgets, §18 enforcement) | 0 |
| UNVALIDATED | 1 (§20 host compatibility) | 1 (§24 host-adapter validation) |
| MISSING | 0 | 0 |

## Fixes made during this audit (cause → fix → test)

1. Run report lacked explicit §17.2 fields (completed/failed-or-blocked tasks,
   runtime assignments, integration outcomes, conflicts, resource usage) →
   `cli.py::_report_sections` + report extension → `tests/test_reporting.py` (5 tests).
2. Integration outcomes/conflicts never recorded as events → `cmd_worktree
   integrate` records `integration_performed` / `integration_conflict` →
   `test02/test03` in test_reporting.py.
3. Report `verification` derived from results with evidence, missing the
   separate verification records → report reads `results/<id>.verification.json`
   → `test02b`.
4. Cancellation outcomes could leak non-canonical `not_running` and never
   recorded `accepted`/`requested` (spec 16.2 five states) → normalization in
   `headless.cancel` + `_canonical_cancellation` clamping + events →
   `TestCancellationOutcomes::test_cancel_live_execution_canonical_outcome`.
5. Real interrupted-run recovery (kill -9 → reconcile → resume) untested →
   `test_interrupted_run_resume_marks_orphan_failed`.
6. `tests/test_security.py` failed standalone (missing helpers import order) →
   import fix (latent, pre-existing).
7. Docs: added docs/roles-and-profiles.md and docs/orchestration-modes.md
   (SOURCE 1 §22 topics 7–8); README + cli.md + state-and-recovery.md refreshed.

## E2E evidence (this audit, real opencode 1.19.6 + real git)

`create-run --request-file` → `execute` (run completed, task T1 completed,
exec-scoped worktree `delegate/<run>/T1/exec-27ca55e80c21`) → `collect-diff`
(136 bytes) → `integrate --strategy patch` (`applied_to_working_tree`) →
`verify-result --verdict passed --reviewer independent_tester` → `cleanup`
→ `report`: **all 13 spec §17.2 fields present**, including
`integration_outcomes`, `verification [(passed, independent_tester)]`,
`resource_usage {executions_total 1, total_duration_seconds 14, events_total 17}`.
Scenario verifications: single (this E2E), parallel + auto + redundant
(`test_orchestration.py`, real redundant `TestRealOpenCodeRedundantWorktree`),
timeout (`test_runtimes.py::test_timeout_enforced`), cancellation outcome states
(`TestCancellationOutcomes`), recovery inspect+resume on a real interrupted run
(`test_interrupted_run_resume_marks_orphan_failed`), plan-approval gate
(`test_high_risk_requires_plan_approval`), destructive-action approval
(`test_merge_requires_confirmation_when_policy_demands`), ambiguous execution
never auto-retried (`test_ambiguous_not_automatically_retried`).

## What remains UNVALIDATED (concrete reasons)

- **Host compatibility (§20)**: no Claude Code / Codex / Antigravity host
  executed the skill in this environment; matrix rows stay "To validate —
  unknown".
- **claude / codex / gemini adapter execution**: CLIs not installed and no
  provider keys available; command construction + parsing are fixture-tested
  only, marked honestly in docs/testing.md.
- **Antigravity execution**: intentionally discovery-only (no verifiable
  public headless CLI); refusal is tested.
- **Budget enforcement (§18)**: `max_run_seconds` / `cost_budget` /
  descendant-concurrency knobs are validated and documented but not enforced
  by the scheduler.
- **Cross-process exit-code observation**: headless children finalized from
  captured output across process boundaries (documented limitation).
