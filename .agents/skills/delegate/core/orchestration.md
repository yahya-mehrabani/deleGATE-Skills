# Orchestration — running and monitoring executions

This module covers the parts of the workflow that happen while work is
running. The scheduling itself is deterministic (the scripts own it); your job
is decisions and judgment.

## Starting a run

1. Create the run: `create-run --request "<request>" --mode <mode>`. The run
   gets a persistent id and a state directory under
   `.agents/delegate/state/runs/<run-id>/`. Everything about the run lives
   there; losing the conversation never loses the run.
2. Import or add tasks (`add-task` per task, or `--plan-file plan.json` for a
   batch). Tasks start `pending`; the scheduler moves them to `ready` when
   dependencies allow.
3. If plan approval is required (`delegation.require_plan_approval: true`) or
   you judge the risk medium+, run `plan --run`, show the user the preview
   (tasks, agents, models, isolation, risk), and record approval with
   `approve --operation plan` — approval is bound to the plan hash, so a
   changed plan invalidates it.

## Execution modes

| Mode | Meaning | When to choose |
|---|---|---|
| `single` | one execution per task | default for independent work |
| `parallel` | many tasks concurrently (graph permits) | fan-out of independent tasks |
| `redundant` | N independent executions of one task | high-stakes or disagreement-prone work |
| `auto` | you choose per task (mode field or redundancy) | default mode |

`parallel` at run level just means the scheduler runs every ready task up to
`execution.max_parallel` (global) and `execution.per_agent_concurrency`
(per-agent). Multiple instances of the same agent are normal: each execution
has its own id, working directory (worktree) and result record.

## Monitoring

- `status --run` — compact state (manifest + every task/execution status).
- `inspect --run` — full detail including process metadata and worktrees.
- `events --run` — the append-only audit trail (every state change).
- A long run: start `execute` in the background of the host, poll `status`.
  The loop is safe to re-enter: `execute` skips tasks that already have a
  non-terminal execution (duplicate prevention).

## Failure handling — read before reacting

Failure classes recorded per execution: `startup_failure`,
`authentication_failure`, `permission_denied`, `timeout`, `process_crash`,
`process_error`, `task_failed`, `result_validation_failure`, `runtime_unavailable`.
Expected handling:

- **timeout** — the engine already terminated the process tree (SIGTERM,
  grace period, SIGKILL) and preserved logs/artifacts. Reconcile state before
  retrying: a timed-out process may still have submitted work.
- **authentication_failure** — stop and report; do not retry blindly.
- **dependency failure** — dependents are marked `blocked` automatically; a
  failed task never invalidates independent successful tasks.
- **result validation failure** — the result record was malformed; treat the
  task as failed and decide: restart with corrected task text, or accept with
  human review.

Partial failure is normal: report completed work, failed work, and blocked
work separately. Never re-run unrelated successful tasks to "fix" one failure.

## Cancellation

`cancel --run` (everything active), or target `--task` / `--execution`.
Cancellation is recorded in stages: requested → accepted → termination
initiated → terminated → outcome unknown. Only claim "cancelled" when the
outcome says so; otherwise the execution may still be running remotely.

## After the loop

1. `collect-results` — validated result records (status, summary, artifacts).
2. `verify --run --task` — independent verification commands run by the
   orchestrator (not the agent). Required before integration when the task
   declares `verification.required`.
3. `integrate` — only after verification passed and approvals recorded.
4. `cleanup --run --action cleanup` — remove worktrees (after patch
   preservation; needs per-task approval under the default policy).
5. `report --run` — the final report: plan, assignments, verification,
   integration, artifacts, resource usage. Summarize honestly for the user.
