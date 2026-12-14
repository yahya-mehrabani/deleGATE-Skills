# State, Recovery, and Failure Handling

## Persistence

JSON/JSONL behind a Storage abstraction (Store class) — replaceable without
touching orchestration logic. Every write is atomic (temp file + fsync +
rename); every mutation holds a per-run lock (flock, O_EXCL fallback with
stale recovery); every status change is validated against the state machines
and recorded as an event.

State machines (transitions validated; terminal states never silently revert):

```
run:    created → awaiting_approval → running → completed | failed | cancelled | abandoned
task:   pending → ready → running → completed | failed | blocked
        blocked → ready | cancelled
        failed/cancelled → ready   (ONLY via explicit selective restart)
exec:   created → starting → submitted → running → completed | failed | timed_out | blocked
        blocked → running | failed | cancelled
```

Every new attempt gets a NEW execution id; the old attempt and its artifacts
are preserved forever.

## Recovery procedure (`resume --run`)

1. Discover incomplete runs (`resume` works per run; list via state dir).
2. Read manifest + state; inspect recorded active executions.
3. Reconcile with real processes — identity = pid + /proc start-time +
   cmdline hint + cwd (PID reuse is detected, not assumed away).
4. Classification: `still_running` (wait/cancel) · `finished_unrecorded`
   (collect) · `never_started` (restart is safe) · `ambiguous` (dead process,
   no result → execution blocked, task blocked if nothing else can continue).
5. Report. Ambiguous executions are NEVER retried automatically — a timeout
   or lost response does not prove the prompt was never submitted. Decide
   explicitly: `restart` (new execution id), `cancel`, or `abandon`.

## Failure classification

| Failure | Handling |
|---|---|
| startup_failure (exit 127) | retry possible after inspection |
| authentication_failure | stop and report |
| permission_denied | mark blocked |
| timeout | reconcile actual state first |
| process_crash (signal) | preserve logs/artifacts, inspect |
| invalid_configuration | reject before execution |
| dependency_failure | block dependents |
| result_validation_failure | re-evaluate or request correction |
| integration_conflict | explicit resolution required |
| runtime_unavailable | permitted fallback (auto only) or stop |

Partial failure preserves successful work: one task's failure never
invalidates independent successful tasks.

## Cancellation stages

requested → accepted → termination initiated → terminated → outcome unknown.
The engine and the cancel command both record stages; "cancelled" is claimed
only when termination was observed. Kills look like crashes to a racing
observer, so the request is registered on the execution record BEFORE the
process is terminated.

## Inspectability

`inspect --run` gives the full picture without the original conversation:
tasks, executions (with process metadata, worktrees, cancellation state),
approvals. `report --run` renders the traceable run report. Everything is
traceable: result/artifact → execution → task → run.
