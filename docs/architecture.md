# delegate architecture

delegate turns one assistant into an orchestrator of many coding agents while
keeping every mechanical concern in a deterministic, testable local layer.

## Layers

```
┌──────────────────────────────────────────────────────────┐
│ Skill (SKILL.md, the orchestrating assistant)            │
│ owns: interpretation, planning, decomposition, role and  │
│ agent/model selection, evaluation, adjudication,         │
│ synthesis, user interaction                              │
├──────────────────────────────────────────────────────────┤
│ Deterministic execution layer (scripts/dgate)            │
│ owns: discovery, authorization checks, scheduling,       │
│ process lifecycle, state, events, worktrees, timeouts,   │
│ cancellation, recovery, artifacts, verification records  │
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
- Herdr requires explicit opt-in plus `HERDR_ENV=1` for current-session
  control.
- Installation ≠ authorization; authorization ≠ configuration; multiple
  concurrent instances of one agent are first-class.
- Capability-aware, version-aware adapters; model/effort validated against
  actual capabilities; unverifiable capabilities stay `unknown`.
- Roles and Task Profiles are separate and composable.
- Dependency-aware orchestration with parallel, redundant execution,
  evaluation, adjudication, and synthesis.
- Durable JSON/JSONL state outside the conversation; versioned Result and
  artifact contracts; verification independent of agent self-reports.
- Git worktree is the default isolation for repo-modifying tasks; it is write
  isolation, not a security sandbox.
- Recovery, cancellation, timeouts, duplicate prevention, and conflict
  handling are first-class.

## Module map (`.agents/skills/delegate/scripts/dgate/`)

| Module | Responsibility |
|---|---|
| `cli.py` | Command interface: JSON on stdout, diagnostics on stderr |
| `orchestrator.py` | Plan validation, scheduling, polling, finalization, approvals, cancellation |
| `state.py` | Durable JSON/JSONL state, transitions, locks, atomic writes, events |
| `config.py` + `yamlmini.py` | Layered configuration with security floor; stdlib YAML subset parser |
| `security.py` | Environment allowlist/denylist, redaction, path containment, trust labels |
| `adapters/` | Agent adapter contract + per-agent implementations |
| `runtimes/` | Runtime contract, headless runtime, Herdr runtime, selection |
| `worktree.py` | Worktree lifecycle, diff collection, safe integration |
| `results.py`, `artifacts.py` | Result contract, verification records, artifact collection |
| `recovery.py` | Reconciliation, resume/restart/abandon |
| `procman.py` | Process spawn/identity/termination, PID-reuse detection |
| `roles.py` | Role/profile library, prompt composition, trust labeling |

## Data flow

1. Plan JSON → `create-run` → run + task records, approval if policy requires.
2. `execute`/`poll` → scheduler starts executions (adapter + runtime), persists
   executions, collects stdout/stderr, parses results via the adapter.
3. Results validated against contract v1.0 and stored; verification recorded
   separately (`<execution>.verification.json`).
4. `worktree integrate` merges/patches accepted changes without touching user
   modifications; `report` produces the final traceable summary.
