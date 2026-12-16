# State and recovery

`<repo>/.agents/delegate/state/runs/<run-id>/`: `manifest.json`, `state.json`, `events.jsonl`, `tasks/`, `executions/`, `approvals/`, `artifacts/<execution-id>/`, plus results. The state folder ignores itself in Git. Writes are atomic and locked.

| Situation | Do |
|---|---|
| Session ended, agents still running | `wait` |
| Machine rebooted or supervisor killed | `inspect`, then `resume`: dead executions become `lost` |
| `lost` | Check its worktree and logs, then `retry --reconciled --note`. Never retry blindly |
| Orphan process reported | `cancel` |
| Failed or timed out | `retry --note` (new attempt, old one kept) |
| Run no longer wanted | `cancel`, or `abandon` (records stay) |

`resume` continues eligible tasks; `inspect` changes nothing. A second `plan` identical to an unfinished run is refused unless `--allow-duplicate`.
