# Consolidation record — source-to-target traceability and rejected approaches

This document maintains the traceable record of where every consolidated
component came from and which candidate approaches were deliberately
rejected. The authoritative Phase 0 evidence lives at repo root
[`docs/consolidation-assessment.md`](../../../docs/consolidation-assessment.md)
(commit `8335e3c` on this branch's history); this record is the component-level
companion that travels with the skill.

## Source-to-target traceability

Candidates were: `vibe-code` (primary structural base), `zed` (planning/CLI/
adjudication reference), `chatgpt` (security/config reference), `gemini`
(adapter/Herdr reference), `claude-extra` (supervisor/lifecycle reference),
`claude-medium` and `vibe-work` (selective ideas only).

| Consolidated component | Source | Derivation |
|---|---|---|
| Package layout, SKILL.md, core/*.md, roles, profiles, examples | vibe-code | Ported; SKILL.md updated for fail-closed authorization and hash-bound approvals |
| `errors.py`, `ids.py`, `vocabulary.py`, `yamlmini.py` | vibe-code | Ported with consolidation vocab additions (profiles, roles, verdicts, approval operations) |
| `locking.py` | vibe-code state.py (RunLock, atomic writes) | **Split into its own module** with bounded-wait semantics documented; cross-process tests added |
| `events.py` | vibe-code state.py (event log) | **Split into its own module**; malformed-line tolerance added with tests |
| `state.py` | vibe-code | Ported minus inline lock/event code; `plan_hash` + `requested_agents` on manifests |
| `security.py` | vibe-code base + chatgpt contracts | Ported; ghp token preserved; PEM redaction verified by test |
| `config.py` | vibe-code + chatgpt floor idea | **Repository-config allowlist** added (protected keys ignored with warning; numeric may only lower, enums only tighten); strictest-wins clamp bug fixed; structural layer validation added |
| `planning.py` | **NEW** (zed contract) | Plan validation extended (profiles/roles/agents/isolation); canonical `plan_hash` over identity-bearing fields; risk classification; plan preview |
| `approval.py` | **NEW** (zed contract) | Operation-specific records bound to `plan_hash`; `auto` evaluates risk and never skips (zed A-02 fix); denial outranks policy |
| `adjudication.py` | **NEW** (zed contract) | Persisted decisions (winner/rationale/decided_by/compared evidence); accepted-execution precedence |
| `adapters/` | vibe-code | Ported; `herdr_kind` hook added; unobserved exit code (`None`) treated as unknown, never failure |
| `runtimes/base.py`, `selection.py`, `headless.py` | vibe-code | Ported; strict-selection semantics unchanged |
| `runtimes/herdr.py` | **REWRITTEN** (gemini safety invariants + vibe-code live-validated pane surface) | argv-only lifecycle replacing vibe-code's `sh -c` templates (vibe-code defect #4): workspace create → pane run → pane read → workspace close; opt-in + `HERDR_ENV=1` at every boundary; real IDs only; `submission_uncertain` tracking; conservative cancel |
| `orchestrator.py` | vibe-code | Fail-closed authorization (two-phase: plan-time recording, execute-time enforcement); hash-bound approval gate; run budgets; adjudication wiring |
| `worktree.py` | vibe-code | Ported; integration checks `worktree_integration` approval operation |
| `procman.py`, `artifacts.py`, `results.py`, `roles.py`, `recovery.py`, `cli.py` | vibe-code | Ported; CLI gains `authorize-agent` and `adjudicate`; discover-agents reports authorization fail-closed |
| Tests | vibe-code suite + **NEW** | All ported suites pass unchanged (123); new `test_consolidation.py` (32), `test_locking_events.py` (9), expanded `test_runtimes.py` Herdr fake-CLI contract tests |
| docs/ | vibe-code docs + **NEW** | Rewritten for the consolidated behavior; consolidation-record.md is new |

## Rejected approaches

Recorded so the same dead ends are not retried:

1. **Raw merge of any candidate tree** — rejected per audit: candidates share
   no code lineage; schemas, state machines, and policy models conflict. The
   adopted approach is vibe-code skeleton + design-level selective adoption.
2. **Adopting chatgpt as the base** (prior audit recommendation) — rejected in
   favor of the task-approved vibe-code base: vibe-code had the broadest
   verified test suite and the most complete orchestration; chatgpt's
   security/config contracts were adopted instead.
3. **Herdr user-configured `sh -c` command templates** (vibe-code) —
   rejected: shell interpolation of configurable strings; replaced by the
   argv-only pane API.
4. **Gemini's `agent start/prompt` Herdr subcommands** — rejected here: they
   could not be verified against an installed herdr CLI in this environment;
   the vibe-code live-validated pane surface (workspace/pane) is the
   evidence-backed contract. The gemini safety invariants (opt-in at every
   boundary, real IDs only, no-focus, no user-pane cleanup) were kept.
5. **Zed's scheduler wholesale** — rejected: headless-coupled handles reject
   Herdr (zed A-03), empty allowlist authorizes everything (A-01), and `auto`
   skips the approval gate (A-02). Adopted: its plan-hash binding, persisted
   adjudication shape, `lost`-state concept, and CLI command surface.
6. **Majority vote as correctness** — rejected in all forms; agreement is
   recorded as metadata with an explicit warning, and integration consumes
   only an accepted (adjudicated or singly-verified) execution.
7. **Silent fallback from a strictly selected runtime** — rejected (spec 6.5);
   fallback exists only within `auto` and is recorded as
   `runtime_fallback_from`.
8. **Repository-granted authorization or Herdr opt-in** — rejected; the
   repository-config allowlist makes these unreachable from repo config.
