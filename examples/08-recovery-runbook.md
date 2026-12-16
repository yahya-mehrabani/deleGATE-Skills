# Sample 8: Recovering an Interrupted Run

1. Discover incomplete runs:
   ```bash
   python3 .agents/skills/delegate/scripts/delegate list-runs
   ```
2. Inspect without mutating state:
   ```bash
   python3 .agents/skills/delegate/scripts/delegate resume --run <run-id> --inspect
   ```
3. Reconcile active/finished processes:
   ```bash
   python3 .agents/skills/delegate/scripts/delegate status --run <run-id>
   ```
4. Collect any finished executions that lacked results:
   ```bash
   python3 .agents/skills/delegate/scripts/delegate collect-results --run <run-id> --execution <exec-id>
   ```
5. Inspect orphaned executions' worktrees (`git -C <worktree-path> diff`), then either adopt/verify them or explicitly restart:
   ```bash
   python3 .agents/skills/delegate/scripts/delegate restart-task --run <run-id> --task <task-id> --reason "verified no work committed; retrying" --acknowledge-ambiguous
   ```
6. Or abandon cleanly without losing artifacts:
   ```bash
   python3 .agents/skills/delegate/scripts/delegate resume --run <run-id> --abandon --reason "superseded by manual fix"
   ```
