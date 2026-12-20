# deleGATE-Skills

**delegate** — a portable, multi-agent orchestration Skill that coordinates
AI coding agents (Claude Code, OpenAI Codex CLI, OpenCode, Gemini CLI,
Antigravity) through one deterministic, tested local execution layer.

This repository contains the **consolidated production implementation**:
one codebase merged from seven independently developed candidate branches,
selected and corrected per the evidence-based Phase 0 assessment
([docs/consolidation-assessment.md](docs/consolidation-assessment.md)),
with every verified defect fixed and regression-tested.

## What it does

- Plans work, decomposes it into tasks, and dispatches multiple coding agents
  in parallel or redundantly (N independent executions of one task compared
  and adjudicated).
- Maintains durable state outside the conversation: runs, tasks, executions,
  hash-bound approvals, verification records, artifacts, and an append-only
  event log.
- Verifies results independently (never trusting agent self-reports) and
  integrates accepted changes through execution-scoped Git worktrees without
  touching user modifications.
- Recovers cleanly from interruptions: ambiguous executions are never
  auto-retried; inspect first, then resume/restart/abandon.

## Quick start

The Skill lives at [`.agents/skills/delegate/`](.agents/skills/delegate/SKILL.md).
Invoke as `/delegate <request>` where the host supports skills, or read the
SKILL.md and follow it.

Run the test suite (stdlib + pytest, no agent CLIs required; live-CLI tests
skip honestly without them):

```bash
cd .agents/skills/delegate
python3 -m pytest tests/ -q
```

## Documentation

Everything is documented inside the skill (progressive disclosure for
hosts with limited context):

| Document | Contents |
|---|---|
| [SKILL.md](.agents/skills/delegate/SKILL.md) | Entry point: non-negotiable rules, workflow, references |
| [core/](.agents/skills/delegate/core/) | Orchestration, planning, task management, model selection, result evaluation, security policy, conflict resolution |
| [docs/architecture.md](.agents/skills/delegate/docs/architecture.md) | Layers, module map, data flow |
| [docs/configuration.md](.agents/skills/delegate/docs/configuration.md) | Layered config, repository security floor, full key reference |
| [docs/cli.md](.agents/skills/delegate/docs/cli.md) | CLI contract: commands, exit codes, fail-closed authorization flow |
| [docs/security-model.md](.agents/skills/delegate/docs/security-model.md) | Trust boundaries, mechanisms, consolidation hardening |
| [docs/state-and-recovery.md](.agents/skills/delegate/docs/state-and-recovery.md) | State layout, guarantees, recovery modes |
| [docs/execution-and-worktrees.md](.agents/skills/delegate/docs/execution-and-worktrees.md) | Isolation, lifecycle, integration gate and safety |
| [docs/agent-adapters.md](.agents/skills/delegate/docs/agent-adapters.md) | Adapter matrix and honest capability status |
| [docs/testing.md](.agents/skills/delegate/docs/testing.md) | 197-test ledger (177 passed + 20 honest skips), real-vs-mocked distinctions |
| [docs/host-compatibility.md](.agents/skills/delegate/docs/host-compatibility.md) | Per-host matrix (unvalidated rows stay unknown by design) |
| [docs/advanced-configuration.md](.agents/skills/delegate/docs/advanced-configuration.md) | Concurrency, redundancy + adjudication, per-run authorization, budgets |
| [docs/gap-report.md](.agents/skills/delegate/docs/gap-report.md) | Known limitations and unverified integrations (honest accounting) |
| [docs/consolidation-record.md](.agents/skills/delegate/docs/consolidation-record.md) | Source-to-target traceability and rejected approaches |

## Non-negotiable rules (short form)

1. Installation ≠ authorization — with no `agents.allow`, nothing is
   authorized; per-run authorization is explicit and recorded.
2. Plan approvals are bound to the canonical plan hash; a material plan
   modification invalidates them, and an explicit denial outranks policy.
3. Redundant disagreement persists evidence and blocks integration until an
   evidence-based adjudication is recorded — majority vote is never proof.
4. Herdr requires user-level opt-in plus `HERDR_ENV=1`; identifiers come only
   from real command output; strict runtime selection never silently falls
   back.
5. Worktree isolation is write isolation, not a security sandbox.

## Status

- Test suite: **197 tests (177 passed + 20 honest skips)** in the
  consolidation environment (pytest 9, Python 3.12; no agent CLIs installed —
  live-CLI suites ship and skip honestly).
- Honest limitations and unverified integrations: see the
  [gap report](.agents/skills/delegate/docs/gap-report.md).

## License

See [LICENSE](LICENSE).
