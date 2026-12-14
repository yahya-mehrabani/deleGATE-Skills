# Execution and Worktrees

Execution semantics: `../core/orchestration.md`, `../core/task-management.md`.
Worktree lifecycle: spec §13 — inspect → baseline → create → branch →
execute → diff → verify → integrate → cleanup, implemented in
`scripts/delegatelib/worktree.py`.

- Each repository-modifying task gets its own worktree + branch
  (`delegate/<run>/<task>`); baseline inspected and recorded first.
- Integration: merge/cherry-pick (needs commits beyond base), patch (applies
  the collected diff incl. intent-to-add untracked files), manual.
- Conflicts abort cleanly; user state preserved; `integration_conflict`
  recorded; never resolved by picking a side.
- Cleanup refuses to destroy unpreserved work; merged branches are deleted,
  unmerged kept unless explicitly forced with approval.
