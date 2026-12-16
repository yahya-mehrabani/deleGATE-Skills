# Conflict resolution

## File-level conflicts (integration)

When integrating a worktree:

- `merge` refuses to run on a dirty main working tree (except delegate's own
  `.agents/delegate/` paths) and aborts cleanly on git conflicts, returning
  `integration_conflict` without resolving anything.
- `patch` applies only the files the task actually touched; if a target file
  was modified by the user since the worktree baseline, integration refuses
  with `integration_conflict` rather than overwriting user work.
- `cherry-pick` and `manual` behave analogously: conflicts are surfaced, never
  auto-resolved by picking a side.

Resolution is always one of: retry the task against the updated baseline,
re-run with merged requirements, or escalate to the user. Silent
"take ours/theirs" is prohibited.

## Result-level conflicts (redundant disagreement)

See result-evaluation.md. Disagreement → adjudication → select / re-verify /
escalate. Both (all) sides are preserved in state until resolution.

## Concurrent-writer conflicts

Repo-modifying tasks never share a working directory: worktree isolation by
default, or exclusive access under `shared` isolation. A refused co-writer is
blocked, not killed.
