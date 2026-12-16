# State and recovery

## Layout

```
.agents/delegate/state/runs/<run-id>/
  manifest.json        run record (status transitions validated)
  state.json           index of tasks/executions/statuses
  events.jsonl         append-only, redacted event log
  tasks/<task-id>.json
  executions/<execution-id>.json
  executions/io/<execution-id>.{stdout,stderr}
  executions/<execution-id>.verification.json
  approvals/<approval-id>.json
  artifacts/           collected artifacts + metadata
```

State is excluded from git via `.git/info/exclude` (never via a tracked
`.gitignore`, which would dirty the tree). Never commit it.

## Guarantees

- **Atomic writes**: temp file + fsync + `os.replace` for every JSON write.
- **File locking**: per-run `flock` (`RunLock`) around state mutations.
- **Append-only events**: every meaningful transition emits a redacted event
  (schema in `scripts/delegate schema event`).
- **Validated transitions**: run/task/execution state machines in
  `dgate/state.py`; terminal states are final except explicit forced restarts
  (recorded as events).
- **Documented extra states** (spec 11.5 permits additional recovery states
  with documented semantics): execution `unknown` - a poll could not classify
  the process (e.g. a runtime reported `idle`); it may resolve to any
  non-terminal state and is treated as active (duplicate prevention and
  recovery treat it as live, never auto-retried). Run `cancelled` ->
  `abandoned` is the only transition out of a terminal run state: abandon
  keeps all state and artifacts for audit while marking the run no longer
  actionable.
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
  inspection (actual process/runtime state) first.
- PID reuse is detected via recorded process identity (pid + start time +
  cmdline); a reused PID is `lost`, never signalled.
- Zombie processes count as exited.
- Known limitation: cross-process polls (separate CLI invocation) cannot
  observe true exit codes of headless children; they classify from captured
  output and process identity. See gap report.
