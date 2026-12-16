# Workflow: multi-task implementation

Pattern: decompose an implementation request into independent or layered
tasks, implement in parallel worktrees, verify, integrate.

1. Profile: `implementation`; roles: `implementer` (+ `tester` on tasks that
   add tests); isolation: `worktree` (default).
2. Plan example: T1 data-model change → T2 feature code (deps: T1) →
   T3 tests (deps: T2). Independent tasks share `max_parallel`.
3. Approval: auto policy requires approval only when risk is high or the plan
   exceeds 3 tasks — present the plan whenever in doubt.
4. Execution: `create-run` → `execute`; poll until quiescent.
5. Verification: run the repo's own test suite against each worktree diff
   (orchestrator-run commands are stronger evidence than agent claims);
   record with `verify-result`.
6. Integration: `worktree collect-diff` per task in dependency order, then
   `worktree integrate --strategy merge` (or `patch`); refuse on conflicts —
   re-run the task against the updated baseline instead of resolving by hand.
7. Report: `report` and synthesize.
