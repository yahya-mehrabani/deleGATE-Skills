# Execution and worktrees

- Modifying tasks run in a worktree on branch `delegate/<run>/<execution>`, under `~/.agents/delegate/worktrees/`, from the commit recorded at planning time. They need a repository with a commit.
- Your uncommitted and untracked files are not visible there.
- Read-only tasks run in your directory when the agent enforces read-only access, otherwise in a worktree. A change made by a read-only task is flagged.
- `shared` isolation for writers edits your tree directly: gated, one writer at a time, nothing to integrate afterwards.
- A dependent task's worktree starts with its dependencies' accepted patches.
- Git hooks are disabled for Delegate's own Git commands.

**Integration** (accepted tasks only, dependencies first): `patch` applies to your working tree without committing; `branch` commits in the task's branch for you to merge. `--check` previews. If anything would collide with your uncommitted work, nothing changes.

**Cleanup** removes worktrees whose changes are integrated, on a prepared branch, or empty. `--discard` removes the rest after `destructive-cleanup` approval. Only Herdr panes Delegate created are closed.
