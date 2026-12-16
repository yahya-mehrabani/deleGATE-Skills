# Herdr Lifecycle State Mapping

| Herdr Observed State | Normalized Meaning | Delegate Execution Status |
|---|---|---|
| `working` | Agent actively executing turn/tools | `running` |
| `idle` | Agent waiting at interactive prompt | `running` (NOT finished — background tasks may still run or prompt awaits next turn) |
| `blocked` | Herdr detected approval or question dialog | `blocked` (escalate to user; never auto-approve) |
| `done` | Agent process exited cleanly | `completed` (still unverified until `verify-result`) |
| `unknown` | Present agent state unclassified | Keep active status and record note/event |

Both `idle` and `done` do not guarantee background subagents finished; always inspect `herdr agent read <name> --source recent-unwrapped` and worktree diffs before collecting or closing created panes.
