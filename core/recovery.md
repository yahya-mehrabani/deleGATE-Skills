# Recovery

## When to run it
At the start of any /delegate invocation, `delegate list-runs` shows runs not in a terminal state. If one exists and the user's request is related (or they asked to resume), assess it.

## Assess
`delegate resume --run R --inspect` reconciles state with reality and returns an assessment without changing anything it isn't sure about:
- **can_continue**: executions still alive and identity-verified.
- **finished_unrecorded**: process exited; exit code recovered from the exit file.
- **orphaned/ambiguous**: process gone or identity mismatched with no exit record; outcome unknown.
- worktrees present, artifacts present, uncommitted work in worktrees.

Report that to the user in a few lines.

## Choose a mode
- **Resume**: continue eligible executions (`resume --run R`), collect finished ones.
- **Selective restart**: `restart-task --run R --task T --reason "..."` creates a fresh attempt (new execution ID) for chosen failed/uncertain tasks after reconciliation. Before restarting an ambiguous one, check its worktree: it may already contain the finished work; adopt it via `collect-results` instead of redoing it.
- **Cancel**: `cancel` active executions (identity verified before any signal).
- **Abandon**: `resume --run R --abandon` marks the run abandoned; artifacts and worktrees stay.
- **Inspect**: read-only view.

## Never
- Treat a timeout or a failed submit as proof the task wasn't started.
- Auto-retry an ambiguous execution.
- Delete worktrees or artifacts during recovery.
