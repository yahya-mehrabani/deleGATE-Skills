# Advanced configuration

## Per-agent concurrency and instance fan-out

```yaml
agents:
  max_concurrency: { codex: 2, claude: 1 }
```

Caps concurrent executions per agent. Multiple instances of the same agent
are allowed up to this limit; every instance is a distinct execution with its
own ID, process, and worktree where applicable.

## Redundant execution

Set per task in the plan: `mode: redundant`, `redundancy_count: N` (N ≥ 2).
Distinct agents are preferred; instances are reused only when too few agents
are eligible. Requires plan approval under `auto`. Results are compared;
disagreement → `adjudication_required`. Majority voting alone is never the
decision rule.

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
task → task_profiles → fixed agent config → adapter default.

## Nested delegation

```yaml
delegation:
  nested: { enabled: true, max_depth: 2 }
```

Off by default. When enabled: child runs record `parent_run_id` and
`delegation_depth`; child processes receive `DELEGATE_NESTING_DEPTH` and are
refused beyond `max_depth`; cancelling a parent cancels active children.

## Budgets and retention

```yaml
limits:
  max_output_bytes: 1048576     # per-stream capture cap
  max_artifact_bytes: 52428800  # artifact size cap
  transcript_retention: artifact
  max_run_seconds: 7200
  cost_budget: 10.0
```

Cost figures, when present, are estimates derived from tokens/timing where
reportable and are always labeled as estimates — never presented as measured
billing.

## Context transfer policy

Context handed between agents is structured (task description, requirements,
findings, evidence, artifact references, open questions). Full transcripts are
never transferred automatically; retention is governed by
`limits.transcript_retention`.
