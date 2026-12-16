# Herdr lifecycle mapping

Normalized runtime states: `working, idle, blocked, done, unknown`.

| Herdr observation | Normalized | Execution status to record |
|---|---|---|
| Agent actively producing / tool running | working | running |
| Agent waiting for the next prompt | idle | running (not complete!) |
| Agent waiting for approval / user input | blocked | blocked |
| Agent finished and exited cleanly | done | completed (still unverified) |
| Can't determine | unknown | leave as is, record event |

Caveats that cause wrong conclusions:
- `idle` or `done` doesn't prove background commands or sub-agents have finished. Check the output and the worktree for pending work before collecting.
- `blocked` can mean an approval you must route to the user. Don't approve on the user's behalf.
- A timeout or submit error is not proof the prompt wasn't delivered.

Record transitions with `delegate set-execution-status --run R --execution E --status running --note "herdr: working"` so the audit trail stays in one place. The CLI validates the transition.
