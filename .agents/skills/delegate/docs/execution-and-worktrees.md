# Execution and worktrees

## Isolation

Default `execution.isolation: worktree`. Repo-modifying profiles
(implementation, bug_fix, refactoring, documentation, testing) get a dedicated
worktree per execution; read-only tasks may share the main working directory. A
plan task can force behavior with `modifies_repo: true|false`.

Under `shared` isolation, repo-modifying tasks require **exclusive** access:
a second concurrent writer is refused (blocked with
`shared_directory_conflict`), never co-scheduled.

Worktrees live under `.agents/delegate/worktrees/<run-id>/<task-id>/<execution-id>/`
with branch `delegate/<run-id>/<task-id>/<execution-id>`. The execution ID is
allocated **before** isolation is prepared (fixes the zed A-04 ordering
defect). Execution scoping is required for redundant mode: multiple executions
of ONE task each get their own worktree and branch and never collide
(regression-tested with the mock agent and proven under two concurrent real
opencode executions modifying the same file in the vibe-code validation
lineage). Creation excludes delegate state from git via `.git/info/exclude`.
Worktree isolation is **not** a security sandbox.

## Lifecycle

1. inspect — `worktree inspect --run-id R --task-id T`
2. create — automatic during scheduling; baseline commit recorded
3. execute — agent cwd is the worktree
4. collect-diff — committed changes since baseline + uncommitted + untracked
   files, as an applicable patch
5. integrate — `merge` \| `cherry-pick` \| `patch` \| `manual`
6. remove — refuses dirty worktrees unless `--force` (destructive: needs
   approval)

## Integration gate (consolidation)

Integration only runs for an **accepted** execution: an explicit adjudication
winner, or — when results agree — the single execution whose verification
verdict is `passed` (`dgate/adjudication.accepted_execution_id`). The CLI
`worktree integrate` additionally requires an approved `worktree_integration`
approval record when the destructive-confirmation policy demands one;
integration is a distinct operation and never inherits the plan approval.

## Integration safety

- `merge` refuses a dirty main tree (delegate's own paths excepted) and aborts
  cleanly on conflicts (`integration_conflict`); nothing is auto-resolved.
- `patch` applies only files the task touched; if the user modified a target
  file since the baseline, integration refuses instead of overwriting.
- User modifications are never silently discarded. Outcomes are recorded as
  `integration_performed` / `integration_conflict` events and surface in the
  run report.
