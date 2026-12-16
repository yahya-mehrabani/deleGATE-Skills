# Task & Execution State Management

## Task State Machine
`pending -> ready -> running -> completed | blocked | failed | cancelled`
- `pending -> ready` happens automatically when every dependency reaches `completed` AND `verification.status == accepted`.
- `blocked` covers dependency failures (`dependency_failed: ...`) and blocked interactive prompts.
- Terminal states (`completed`, `failed`, `cancelled`) never silently revert; only `delegate restart-task` reopens them with an explicit `task_reopened` event and forces a fresh `execution_id`.

## Execution State Machine
`created -> starting -> submitted -> running -> completed | failed | timed_out | cancelled | orphaned`
- `starting` (process/pane initiated) and `submitted` (prompt handed off) are tracked distinctly from `running` because process startup does not prove task acceptance.
- `orphaned` indicates the process vanished without an exit record or failed PID+start-time verification; outcome is unknown.

## Identity Separation
Agent identity (`codex`), Task identity (`t1`), and Execution identity (`exec-...`) are distinct. Three concurrent Codex instances produce one agent ID, three execution IDs, three runtime sessions, and three independent artifact/result sets.
