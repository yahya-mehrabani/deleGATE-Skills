# Advanced configuration

## Per-agent concurrency and instance fan-out

```yaml
agents:
  max_concurrency: { codex: 2, claude: 1 }
```

Caps concurrent executions per agent. Multiple instances of the same agent
are allowed up to this limit; every instance is a distinct execution with its
own ID, process, and worktree where applicable.

## Redundant execution and adjudication

Set per task in the plan: `mode: redundant`, `redundancy_count: N` (N ≥ 2).
Distinct agents are preferred; instances are reused only when too few agents
are eligible. Redundant execution raises plan risk to medium, which requires
plan approval under `auto` (hash-bound). Results are compared; disagreement
persists comparison evidence on the task and marks it
`adjudication_required` — integration stays blocked until a decision is
recorded:

```bash
scripts/delegate adjudicate --run-id R --task-id T \
  --winner-execution E --rationale "evidence-based reason"
```

Majority voting alone is never the decision rule.

## Model / effort per profile

```yaml
agents:
  config:
    codex:
      models:
        - name: gpt-5-codex
          efforts: [medium, high, extra_high]
      task_profiles:
        implementation: { model: gpt-5-codex, effort: high }
        code_review:    { model: gpt-5-codex, effort: extra_high }
```

Combinations outside the declared `models` list are rejected. Precedence:
task → task_profiles → fixed agent config → adapter default. Repository
configuration may contribute `agents.config` but never `agents.allow`.

## Per-run agent authorization

Without a user-level allowlist, authorize agents explicitly per run:

```bash
scripts/delegate authorize-agent --run-id R --agents codex,claude
scripts/delegate authorize-agent --run-id R --agents opencode --deny --reason "untrusted"
```

Authorization is an approval record scoped to the run; it never mutates
user-level configuration, and a refusal blocks execution.

## Nested delegation

```yaml
delegation:
  nested: { enabled: true, max_depth: 2 }
```

Off by default (and a repository cannot enable it). When enabled: child runs
record `parent_run_id` and `delegation_depth`; child processes receive
`DELEGATE_NESTING_DEPTH` and are refused beyond `max_depth`; cancelling a
parent cancels active children.

## Budgets and retention

```yaml
limits:
  max_output_bytes: 1048576     # per-stream capture cap
  max_artifact_bytes: 52428800  # artifact size cap
  transcript_retention: artifact
  max_run_seconds: 7200         # enforced: budget exhaustion cancels + fails the run
  cost_budget: 10.0
```

`max_run_seconds` is actively enforced by the orchestrator (the run fails
`budget_exceeded` with the event recorded). Cost figures, when present, are
estimates derived from tokens/timing where reportable and are always labeled
as estimates — never presented as measured billing.

## Context transfer policy

Context handed between agents is structured (task description, requirements,
findings, evidence, artifact references, open questions). Full transcripts are
never transferred automatically; retention is governed by
`limits.transcript_retention`.
