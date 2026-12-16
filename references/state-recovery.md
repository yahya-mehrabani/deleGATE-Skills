# State and recovery

## On-disk layout

```
.agents/delegate/state/runs/<run_id>/
  manifest.json        # run record (status, request, timestamps)
  state.json           # cached status snapshot
  tasks/<task_id>.json # task records (profile, role, deps, agent_request)
  executions/<eid>.json# execution records (status, model_selection, io paths)
  executions-io/<eid>.{prompt,out,err,rc,done,pid,wrap}
  results/<eid>.result.json  # normalized Result contracts
  adjudications/<task_id>.json
  approvals/           # recorded plan approvals
  artifacts/           # collected artifact copies
  events.jsonl         # append-only audit trail
```

## Statuses

- Task: `pending -> ready -> running -> completed | failed | blocked |
  cancelled | timed_out`.
- Execution: `created -> starting -> submitted -> running -> completed |
  failed | cancelled | timed_out`.

Terminal states are immutable: any transition out of them is rejected
`invalid_state` (7). Duplicate prevention: at most one ACTIVE execution per
task; a second attempt exits 5 `duplicate_execution`.

## Dependency integrity

`task-set --depends-on` validates existence (`not_found`), rejects
self-dependencies and any edge that would close a cycle (`invalid_state`,
iterative reachability check). Cycle creation would stall the scheduler
forever, so it is refused at write time.

## Recovery

`delegate resume RUN --mode MODE`:

- `inspect` — report current state WITHOUT modifying anything; includes the
  honest note: a timeout or communication failure never proves a prompt was
  not submitted; ambiguous executions are not retried automatically.
- `resume` — re-drive an interrupted run to quiescence.
- `cancel` — request cancellation of in-flight executions.
- `abandon` — mark the run abandoned; state and artifacts are preserved.

## Events

`events.jsonl` is append-only and records: run_created, task_created,
task_updated, execution_created, input_submitted, process_started,
status_changed, execution_timed_out, result_validated, verification_recorded,
adjudication_completed, dependency_failed, run_finalized, and more. The e2e
suite asserts a non-trivial audit trail for a standard run.
