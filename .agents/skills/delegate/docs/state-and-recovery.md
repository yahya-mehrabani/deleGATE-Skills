# State and recovery

## Layout

```
.agents/delegate/state/runs/<run-id>/
  manifest.json        run record (status transitions validated; carries plan_hash,
                       requested_agents, plan_approval)
  state.json           index of tasks/executions/statuses
  events.jsonl         append-only, redacted event log (see dgate/events.py)
  tasks/<task-id>.json            incl. persisted adjudication decisions
  executions/<execution-id>.json
  executions/io/<execution-id>.{stdout,stderr}
  executions/<execution-id>.verification.json
  approvals/<approval-id>.json    hash-bound, operation-specific
  artifacts/           collected artifacts + metadata
```

State is excluded from git via `.git/info/exclude` (never via a tracked
`.gitignore`, which would dirty the tree). Never commit it.

## Guarantees

- **Atomic writes**: temp file + fsync + `os.replace` for every JSON write
  (`dgate/locking.py`).
- **File locking**: per-run `flock` (`RunLock`, bounded wait — contention
  beyond the timeout raises `ConflictError` instead of blocking forever).
- **Append-only events**: every meaningful transition emits a redacted event
  (schema in `scripts/delegate schema event`; module `dgate/events.py`, split
  from the state store during consolidation). A malformed trailing line (a
  crash mid-append) is skipped on read and counted in diagnostics.
- **Validated transitions**: run/task/execution state machines in
  `dgate/state.py`; terminal states are final except explicit forced restarts
  (recorded as events).
- **Documented extra states** (spec 11.5 permits additional recovery states
  with documented semantics): execution `unknown` — a poll could not classify
  the process; it may resolve to any non-terminal state and is treated as
  active (duplicate prevention and recovery treat it as live, never
  auto-retried). Run `cancelled` → `abandoned` is the only transition out of
  a terminal run state: abandon keeps all state and artifacts for audit while
  marking the run no longer actionable.
- **Unique IDs**: every execution attempt gets a fresh execution ID.
- **Duplicate prevention**: `add_execution` refuses a second active execution
  for a running task (redundant mode is the explicit exception).

## Recovery modes (`resume --mode ...`)

| Mode | Behavior |
|---|---|
| `inspect` | Read-only assessment: classifies each non-terminal execution as `continue` / `finalizable` / `orphaned` / `lost` / `ambiguous`, plus unstarted tasks and a recommendation |
| `resume` | Finalize executions that actually exited (polls live ones first); mark orphans/lost as failed; leaves live executions running |
| `restart` | Selective restart of one failed task — new execution ID, prior attempts preserved; refused while any execution is active or ambiguous |
| `cancel` | Cancellation with per-execution outcomes (`requested/accepted/termination_initiated/terminated/unknown`) |
| `abandon` | Stop orchestrating; keep all state and artifacts; run marked `abandoned` |

## Rules

- A timeout or lost response **never proves the prompt was not submitted**.
  `ambiguous` executions are never retried automatically; they require
  inspection (actual process/runtime state) first. Herdr executions record
  `submission_uncertain` for exactly this reason.
- PID reuse is detected via recorded process identity (pid + start time +
  cmdline); a reused PID is `lost`, never signalled.
- Zombie processes count as exited.
- Run budget: when `limits.max_run_seconds` is exhausted, active executions
  are cancelled, pending work fails `budget_exceeded`, and the event
  `run_budget_exceeded` is recorded before the run finalizes as failed.
- Known limitation: cross-process polls (separate CLI invocation) cannot
  observe true exit codes of headless children; they classify from captured
  output and process identity. See gap report.
