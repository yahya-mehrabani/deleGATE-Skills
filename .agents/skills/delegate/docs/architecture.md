# delegate architecture

delegate turns one assistant into an orchestrator of many coding agents while
keeping every mechanical concern in a deterministic, testable local layer.

This is the **consolidated implementation**: one production codebase derived
from seven independently developed candidate branches, selected and merged
per the Phase 0 assessment ([repo root `docs/consolidation-assessment.md`](../../../../docs/consolidation-assessment.md)).

## Layers

```
┌──────────────────────────────────────────────────────────┐
│ Skill (SKILL.md, the orchestrating assistant)            │
│ owns: interpretation, planning, decomposition, role and  │
│ agent/model selection, evaluation, adjudication,         │
│ synthesis, user interaction                              │
├──────────────────────────────────────────────────────────┤
│ Deterministic execution layer (scripts/dgate)            │
│ owns: discovery, fail-closed authorization, scheduling,  │
│ process lifecycle, state, events, worktrees, budgets,    │
│ timeouts, cancellation, recovery, artifacts,             │
│ verification records, persisted adjudication             │
├───────────────────────────────────┬──────────────────────┤
│ Agent adapters (claude, codex,    │ Runtimes (headless,  │
│ opencode, gemini, antigravity,    │ herdr) behind one    │
│ mock) behind one contract         │ runtime contract     │
└───────────────────────────────────┴──────────────────────┘
```

## Fixed architectural decisions

- Skill entry point `delegate`, invoked as `/delegate` where supported; no
  dedicated MCP server (interfaces stay modular for a future one).
- Headless and Herdr are independent runtimes sharing one runtime contract.
  Default runtime `auto`; strict runtime selection never silently falls back.
- Herdr requires explicit user-level opt-in plus `HERDR_ENV=1` for
  current-session control; repository configuration cannot grant it.
- **Authorization is fail-closed**: installation never implies authorization.
  With no `agents.allow` list, discovery enumerates agents but authorizes
  none; each run requires explicit per-run authorization (`authorize-agent`)
  recorded as an approval record, or a user-level allowlist.
- **Plan approval is hash-bound**: `planning.plan_hash` canonicalizes the
  identity-bearing task fields; approvals record `(operation, plan_hash)`;
  execution recomputes the hash and refuses on mismatch — any material plan
  modification invalidates prior approvals. The `auto` policy *evaluates*
  risk from the plan (redundant execution, >3-task fan-out, shared-directory
  writes) and never silently skips the gate.
- **Adjudication is persisted**: redundant disagreement records comparison
  evidence on the task and blocks integration until an evidence-based
  decision (`adjudicate --winner-execution --rationale`) is recorded.
- **Budgets are enforced**: `limits.max_run_seconds` cancels active work and
  fails the run with `budget_exceeded` when exhausted.
- Capability-aware, version-aware adapters; model/effort validated against
  actual capabilities; unverifiable capabilities stay `unknown`.
- Durable JSON/JSONL state outside the conversation; versioned Result and
  artifact contracts; verification independent of agent self-reports.
- Git worktree is the default isolation for repo-modifying tasks; it is write
  isolation, not a security sandbox.
- Recovery, cancellation, timeouts, duplicate prevention, and conflict
  handling are first-class.

## Module map (`scripts/dgate/`)

| Module | Responsibility |
|---|---|
| `cli.py` | Command interface: JSON on stdout, diagnostics on stderr |
| `orchestrator.py` | Plan intake, scheduling, polling, finalization, approval gates, cancellation, budgets |
| `planning.py` | Plan validation, canonical `plan_hash`, risk classification, plan preview |
| `approval.py` | Operation-specific, hash-bound approval records and gates |
| `adjudication.py` | Persisted evidence-based decisions; accepted-execution precedence |
| `state.py` | Durable JSON/JSONL state, validated state machines, atomic writes |
| `locking.py` | Per-run `flock` (bounded wait), atomic write primitives |
| `events.py` | Append-only, redacted event log (JSONL) |
| `config.py` + `yamlmini.py` | Layered configuration with a repository security floor; stdlib YAML subset parser |
| `security.py` | Environment allowlist/denylist, redaction, path containment, trust labels |
| `adapters/` | Agent adapter contract + per-agent implementations |
| `runtimes/` | Runtime contract, selection, headless runtime, Herdr pane runtime |
| `worktree.py` | Execution-scoped worktree lifecycle, diff collection, safe integration |
| `results.py`, `artifacts.py` | Result contract, verification records, artifact collection |
| `recovery.py` | Reconciliation, resume/restart/abandon |
| `procman.py` | Process spawn/identity/termination, PID-reuse detection |
| `roles.py` | Role/profile library, prompt composition, trust labeling |

## Data flow

1. Plan JSON → `create-run` → run + task records, canonical `plan_hash`
   recorded, approval created when policy requires (bound to the hash).
2. `begin`/`execute` → authorization gate (fail closed) → approval gate →
   scheduler starts executions (adapter + runtime), persists executions,
   collects stdout/stderr, parses results via the adapter.
3. Results validated against contract v1.0 and stored; verification recorded
   separately (`<execution>.verification.json`); redundant disagreement
   persists comparison evidence and requires `adjudicate`.
4. `worktree integrate` merges/patches accepted changes without touching user
   modifications; `report` produces the final traceable summary.
