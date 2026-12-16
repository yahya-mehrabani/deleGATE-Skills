# State Persistence & Recovery

## Discovery & Inspection
On every `/delegate` invocation, run `delegate list-runs` to check for `active` runs.
If an incomplete run relates to the current workspace/request, run `delegate resume --run <run_id> --inspect` first (read-only) to inspect:
- `can_continue`: verified active processes (`pid + start_time` matched) or live Herdr panes.
- `finished`: completed processes whose exit code was recorded and need `collect-results`.
- `ambiguous`: `orphaned` executions where the process vanished without an exit record.
- `worktrees`: active worktrees and uncommitted edit status.

## Recovery Modes
- **Resume (`delegate resume --run <id>`):** Reconciles finished/active states and allows continuing eligible ready/running work.
- **Selective Restart (`delegate restart-task --run <id> --task <t> --reason "..."`):** Reopens failed/cancelled tasks (or `orphaned` tasks ONLY with `--acknowledge-ambiguous` after inspecting worktrees/artifacts) and assigns a brand-new `execution_id`.
- **Cancel (`delegate cancel`):** Sends verified SIGTERM -> grace -> SIGKILL (or Herdr `ctrl+c`) and records exact outcome (`terminated` vs `termination_initiated` vs `unknown`).
- **Abandon (`delegate resume --run <id> --abandon`):** Marks the run abandoned while keeping artifacts and worktrees intact.
- **Inspect (`--inspect` / `delegate report`):** Read-only inspection independent of conversation history.

Never treat a submission timeout or lost connection as proof a prompt was never delivered, and never auto-retry an ambiguous execution.
