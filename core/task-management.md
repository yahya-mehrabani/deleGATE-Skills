# Task management

## Task record (key fields)
`task_id, run_id, description, objective, acceptance[], profile, role, agents[], depends[], isolation, access, mode, status, verification{status, evidence[]}, executions[], artifacts[]`

## Task state machine
```
pending -> ready -> running -> completed
                        |----> blocked   (permission/input needed, or dependency failed)
                        |----> failed
                        |----> cancelled
```
- `pending -> ready` happens automatically once dependencies are completed and accepted.
- `blocked -> running` when a blocked execution resumes; `blocked -> cancelled/failed` otherwise.
- Terminal states (`completed, failed, cancelled`) do not revert silently. The one controlled exception is `restart-task`, which records an explicit `task_reopened` event with a reason and requires a **new** execution ID for the new attempt; earlier attempts stay on disk.

## Verification status (separate from task status)
`pending -> accepted | rejected`. A task with `status=completed, verification=pending` is NOT done as far as dependents are concerned.

## Execution state machine
```
created -> starting -> submitted -> running -> completed
                                       |-----> blocked -> running
                                       |-----> failed
                                       |-----> timed_out
                                       |-----> cancelled
                                       `-----> orphaned   (recovery; ambiguous)
```
Illegal transitions are rejected by the CLI. Don't try to force them by editing JSON.

## Identity
Agent identity != execution identity. Three Codex instances on three tasks = one agent id, three execution ids, three sessions, three worktrees, three result records.
