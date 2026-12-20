# Orchestration semantics

Modes: `single` (one execution per task), `parallel` (independent tasks run
concurrently), `auto` (Skill decides; single for simple requests, parallel when
tasks are independent), `redundant` (N independent executions of one task,
compared afterwards).

## Scheduling

- The scheduler repeatedly: promotes `pending` tasks whose dependencies are
  `completed` (and not verification-failed) to `ready`, then starts ready tasks
  while `execution.max_parallel` allows.
- Per-agent limits: `agents.max_concurrency.<agent>` caps concurrent
  executions of one agent. Multiple concurrent instances of the same agent are
  supported (each gets its own execution ID and process).
- A task whose runtime/agent cannot be started is `blocked` with a failure
  class (`runtime_unavailable`, `shared_directory_conflict`); its dependents
  stay pending. Blocking one task never invalidates independent tasks.
- Execution states: `created → starting → submitted → running →
  completed/failed/timed_out/cancelled/unknown`, with `blocked` as an
  intermediate. Fast completions observed between polls may skip visible
  intermediate samples; the transitions `created → running` and
  `submitted → completed/failed` are therefore legal.
- Terminal states are final; only an explicit forced restart (recorded as an
  event) re-opens a task.
- Run-level budget: `limits.max_run_seconds` bounds the whole run; when the
  budget is exhausted, active executions are cancelled, pending work fails
  with `budget_exceeded`, and the run finalizes as failed with the event
  `run_budget_exceeded` recorded.

## Redundant execution and adjudication

`mode: redundant` with `redundancy_count: N` produces N executions, preferring
distinct agents. Independence: separate execution IDs, processes, prompts, and
(isolation permitting) worktrees. Results are compared after completion; any
disagreement sets `adjudication_required`, persists the comparison evidence on
the task, and blocks integration until a decision is recorded with
`adjudicate` (winner execution, rationale, decided_by, compared evidence).
Agreement is evidence, not proof of correctness — adjudication weighs:
verification results, evidence quality, reproducibility, and requirement fit.
Majority voting alone is never accepted.

## Failure classification

Every terminal execution carries a failure class: `startup_failure`,
`authentication_failure`, `permission_denied`, `timeout`, `process_crash`,
`invalid_configuration`, `dependency_failure`, `result_validation_failure`,
`integration_conflict`, `runtime_unavailable`, `cancelled`, `unknown`.
Adapters map provider-specific errors into this vocabulary; unmappable errors
are `unknown` with raw detail preserved.

## Retry policy

Retries are conservative and explicit: `resume --mode restart` issues a fresh
execution ID for a failed task. Automatic retries happen only for
classifications that provably never reached the agent (`startup_failure`);
anything ambiguous requires inspection first (see state-and-recovery).

## Nested delegation

Disabled by default. When enabled (`delegation.nested.enabled`), child runs
record `parent_run_id` and `delegation_depth`; `DELEGATE_NESTING_DEPTH` is
exported to child processes and validated against `max_depth`. Cancellation of
a parent cancels its active child executions.
