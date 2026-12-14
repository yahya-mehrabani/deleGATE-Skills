# Architecture Overview

Delegate separates *reasoning* from *deterministic execution*:

```
                 User / Host Agent (the orchestrator LLM)
                      |
                 Delegate Skill  (SKILL.md + core/*.md — planning, judgment)
                      |
             Deterministic Execution Layer
             (scripts/delegate CLI + scripts/delegatelib/*)
                      |
      +---------------+----------------+
      |               |                |
  State Store    Runtime Layer    Agent Adapter Layer
  (JSON/JSONL)   headless | herdr   claude/codex/opencode/gemini/agy/mock
      |               |                |
  events.jsonl   subprocess /      provider CLIs
  tasks/ execs/  (future: panes)
  approvals/
  artifacts/ worktrees/
```

## Component responsibilities

| Component | Owns | Never does |
|---|---|---|
| Skill (LLM) | intent, decomposition, agent/model selection, plan approval, result evaluation, adjudication decisions, synthesis | process management, state writes, provider CLI details |
| Execution layer | config validation, discovery, scheduling, concurrency, state/events, worktrees, timeouts, artifacts, result validation, recovery | task content decisions, quality judgments |
| Runtimes | execution-environment specifics behind the Runtime Contract | provider CLI construction |
| Adapters | provider CLI construction, output parsing, capability descriptors, error classification | scheduling, policy |

## Key contracts (schemas in `schemas/`)

- **Run / Task / Execution** — persistent identities; validated state machines.
- **Capability Descriptor** — version-aware; unknown stays unknown (§7.5).
- **Result** (v1.0) — the agent's claim; schema-validated, `requires_human_review`
  forced true because agent output is untrusted.
- **Evidence** — provenance-first (`implementing_agent` … `orchestrator`).
- **Artifact** — id, run/task/exec linkage, sha256, size, trust classification.
- **Approval** — one operation each; plan approvals bound to the plan hash.

## Invariants worth remembering

1. Installation ≠ authorization; configuration cannot weaken security floors.
2. A completed Result ≠ accepted Task; verification is separate and
   orchestrator-run.
3. Worktree isolation ≠ security sandbox.
4. Majority vote ≠ correctness; adjudication weighs evidence.
5. Ambiguous executions are never auto-retried; new attempts get new ids.
6. No MCP server in this architecture (interfaces stay modular for one later).

Implementation mapping: `scripts/delegatelib/` — `state.py` (store),
`scheduler.py` (engine), `runtimes/`, `adapters/`, `worktree.py`,
`artifacts.py`, `results.py`, `verification.py`, `recovery.py`, `report.py`,
`config.py`, `prompt.py` (trust fencing), `redact.py` (secrets/env).
