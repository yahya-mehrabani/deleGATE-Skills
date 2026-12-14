"""Git Worktree lifecycle: inspect, create, diff, integrate, cleanup (spec §13).

Worktree isolation gives each repository-modifying task an independent
working directory on its own branch. It is working-directory isolation, NOT a
security sandbox (spec §14.8) — that statement is part of the contract, not a
caveat to be relaxed.

Baseline protection: before any worktree is created the repository status is
inspected and recorded; user modifications are never overwritten and never
silently included in delegated changes.
"""

import os
import subprocess

from . import events as events_lib
from . import ids as ids_lib
from .errors import ExecutionError, StateError, UsageError


def _git(cwd, *args, check=True):
    completed = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=120
    )
    if check and completed.returncode != 0:
        raise ExecutionError(
            f"git {' '.join(args)} failed (exit {completed.returncode}): "
            f"{(completed.stderr or completed.stdout or '').strip()[:500]}"
        )
    return completed


def inspect_repository(repo_root):
    head = _git(repo_root, "rev-parse", "HEAD").stdout.strip()
    branch = _git(repo_root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    tracked = _git(repo_root, "status", "--porcelain", "--untracked-files=no").stdout
    untracked = _git(repo_root, "status", "--porcelain").stdout
    tracked_entries = [line for line in tracked.splitlines() if line.strip()]
    untracked_entries = [
        line for line in untracked.splitlines()
        if line.strip() and not line.strip().startswith("?? .agents/delegate/state/")
        and line.strip() != "?? .gitignore"
    ]
    return {
        "head": head,
        "branch": branch,
        "dirty_entries": tracked_entries,
        "untracked_entries": untracked_entries,
        "has_user_changes": bool(tracked_entries or untracked_entries),
        "is_worktree": ".git" in os.path.abspath(repo_root + "/.git") and
                       os.path.isfile(os.path.join(repo_root, ".git")),
    }


def create_worktree(store, config, run_id, task_id, execution_id, repo_root, base_commit=None):
    """Create an isolated worktree + branch for a task execution.

    Path and branch are EXECUTION-scoped: a task with multiple independent
    executions (redundant mode, restart attempts) must never collide on the
    same worktree or branch.
    """
    repo_root = os.path.abspath(repo_root)
    inspection = inspect_repository(repo_root)
    base = base_commit or inspection["head"]
    run_dir = store.require_run_dir(run_id)
    worktrees_root = os.path.join(run_dir, "worktrees", task_id)
    os.makedirs(worktrees_root, exist_ok=True)
    scope = execution_id or ids_lib.new_execution_id()
    path = os.path.join(worktrees_root, scope)
    branch = (
        f"delegate/{run_id.split('-', 1)[-1][:10]}/"
        f"{task_id.split('-', 1)[-1][:10]}-{scope.split('-', 1)[-1][:8]}"
    )
    _git(repo_root, "worktree", "add", "-b", branch, path, base)
    record = {
        "path": os.path.relpath(path, os.path.dirname(store.repo_root)) if False else path,
        "branch": branch,
        "base_commit": base,
        "base_branch": inspection["branch"],
        "baseline_dirty": inspection["has_user_changes"],
        "created_at": events_lib.now_iso(),
        "diff_collected": False,
        "patch_artifact": None,
        "integrated": False,
    }
    events_lib.append_event(
        run_dir, run_id, "worktree_created",
        {"path": path, "branch": branch, "base": base, "baseline_dirty": inspection["has_user_changes"]},
        task_id=task_id, execution_id=execution_id,
    )
    return record


def collect_diff(store, config, run_id, task_id, execution_id, worktree_record):
    """Collect the full diff (incl. intent-to-add untracked files) as a patch artifact."""
    wt = worktree_record["path"]
    if not os.path.isdir(wt):
        raise NotFound(f"worktree path missing: {wt}")
    # Intent-to-add makes untracked files visible in git diff without staging
    # their content in the index of the MAIN repo (this is the task's own worktree).
    untracked = _git(wt, "ls-files", "--others", "--exclude-standard").stdout.split()
    if untracked:
        _git(wt, "add", "-N", "--", *untracked, check=False)
    # Full change set = committed work since the baseline + uncommitted work.
    base = worktree_record.get("base_commit") or "HEAD"
    committed = _git(wt, "diff", base, "HEAD", check=False).stdout if base != "HEAD" else ""
    uncommitted = _git(wt, "diff", "HEAD").stdout
    diff = committed + uncommitted
    status = _git(wt, "status", "--porcelain").stdout
    from . import artifacts as artifacts_lib

    artifact = artifacts_lib.collect_artifact(
        store, config, run_id, task_id, execution_id,
        artifact_type="patch",
        content=diff if diff.strip() else "# (no changes made by agent)\n",
        name=f"{task_id}.patch",
        trust="untrusted",
    )
    worktree_record["diff_collected"] = True
    worktree_record["patch_artifact"] = artifact["path"]
    worktree_record["status_porcelain"] = status
    events_lib.append_event(
        store.run_dir(run_id), run_id, "worktree_diff_collected",
        {"patch": artifact["path"], "files_changed": len([l for l in status.splitlines() if l.strip()])},
        task_id=task_id, execution_id=execution_id,
    )
    return artifact, diff, status


def integrate(store, config, run_id, task_id, strategy="merge", force=False, worktree_record=None):
    """Integrate an accepted task's worktree into its base branch.

    Preconditions: patch/diff must already be collected (cleanup safety), the
    task's verification must have passed, and destructive confirmation policy
    is enforced by the CLI layer. Conflicts are explicit failures — this
    function never resolves a conflict by picking a side.
    """
    wt = worktree_record["path"]
    base_branch = worktree_record.get("base_branch") or "main"
    branch = worktree_record["branch"]
    repo_root = store.repo_root

    if strategy == "manual":
        return {"strategy": "manual", "status": "manual_required", "branch": branch}

    if strategy == "patch":
        patch_path = worktree_record.get("patch_artifact")
        if not patch_path:
            raise UsageError("patch integration requires a collected diff patch first")
        patch_abs = os.path.join(store.run_dir(run_id), patch_path)
        _git(repo_root, "apply", "--check", os.path.abspath(patch_abs))
        _git(repo_root, "apply", os.path.abspath(patch_abs))
        result = {"strategy": "patch", "status": "applied_to_index_free_worktree", "branch": branch}
        events_lib.append_event(store.run_dir(run_id), run_id, "integration_completed",
                                {"strategy": "patch", "task_id": task_id}, task_id=task_id)
        worktree_record["integrated"] = True
        return result

    if strategy in ("merge", "cherry-pick"):
        current = _git(repo_root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if current != base_branch:
            raise StateError(
                f"integration requires the base branch '{base_branch}' to be checked out at "
                f"the repository root (currently '{current}'); refusing to switch branches implicitly"
            )
        # Tracked modifications block integration (user work protection).
        # Untracked files are protected by git itself: a merge/cherry-pick
        # that would overwrite them aborts without touching them.
        dirty = _git(repo_root, "status", "--porcelain", "--untracked-files=no").stdout.strip()
        if dirty and not force:
            raise StateError(
                "repository root has uncommitted changes; integration refused to protect "
                "user work. Commit/stash them first, or pass --force with explicit approval."
            )
        if strategy == "merge":
            base_commit = worktree_record.get("base_commit")
            commits = _git(wt, "log", "--oneline", f"{base_commit}..HEAD", check=False).stdout.strip()
            if not commits:
                raise StateError(
                    "merge requested but the worktree branch has no commits beyond its base; "
                    "the agent's changes are uncommitted — collect the diff (delegate worktree) "
                    "and integrate with --strategy patch, or re-run with an agent that commits"
                )
            completed = _git(repo_root, "merge", "--no-ff", "--no-edit", branch, check=False)
        else:
            base_commit = worktree_record.get("base_commit")
            commits = _git(wt, "log", "--reverse", "--format=%H", f"{base_commit}..HEAD").stdout.split()
            if not commits:
                raise UsageError("cherry-pick requested but the worktree branch has no commits beyond its base")
            completed = None
            for commit in commits:
                completed = _git(repo_root, "cherry-pick", commit, check=False)
                if completed.returncode != 0:
                    break
        if completed.returncode != 0:
            _git(repo_root, "merge", "--abort", check=False) if strategy == "merge" else _git(repo_root, "cherry-pick", "--abort", check=False)
            message = (completed.stderr or completed.stdout or "").strip()[:800]
            events_lib.append_event(store.run_dir(run_id), run_id, "integration_conflict",
                                    {"strategy": strategy, "task_id": task_id, "message": message}, task_id=task_id)
            raise ExecutionError(
                f"{strategy} produced conflicts; the operation was aborted and user state "
                f"preserved. Resolve manually or route to an independent adjudicator. Detail: {message}"
            )
        worktree_record["integrated"] = True
        events_lib.append_event(store.run_dir(run_id), run_id, "integration_completed",
                                {"strategy": strategy, "task_id": task_id}, task_id=task_id)
        return {"strategy": strategy, "status": "integrated", "branch": branch}

    raise UsageError(f"unknown integration strategy: {strategy!r}")


def cleanup_worktree(store, run_id, task_id, worktree_record, force=False):
    """Remove a worktree; refuse while uncommitted changes exist unless the
    patch has already been preserved as an artifact (never destroy work)."""
    wt = worktree_record["path"]
    branch = worktree_record["branch"]
    repo_root = store.repo_root
    if not os.path.isdir(wt):
        return {"removed": False, "reason": "worktree path already gone"}
    status = _git(wt, "status", "--porcelain").stdout.strip()
    if status and not worktree_record.get("diff_collected") and not force:
        raise StateError(
            "worktree still has uncommitted changes and no preserved patch; collect the "
            "diff first (delegate worktree --action diff) or pass --force with approval"
        )
    remove_args = ["worktree", "remove"]
    if force:
        remove_args.append("--force")
    remove_args.append(wt)
    _git(repo_root, *remove_args, check=False)
    # Branch deletion only when fully merged, or with force + approval; never destroy unmerged work silently.
    merged = _git(repo_root, "branch", "--merged", worktree_record.get("base_branch") or "main").stdout
    merged_names = [line.strip().lstrip("+*").strip() for line in merged.splitlines()]
    branch_merged = branch in merged_names
    if branch_merged:
        _git(repo_root, "branch", "-d", branch, check=False)
        deleted = "merged"
    elif force:
        _git(repo_root, "branch", "-D", branch, check=False)
        deleted = "forced"
    else:
        deleted = "kept_unmerged"
    events_lib.append_event(store.run_dir(run_id), run_id, "worktree_cleaned",
                            {"task_id": task_id, "branch": branch, "branch_outcome": deleted}, task_id=task_id)
    return {"removed": True, "branch_outcome": deleted}


def NotFound(message):
    from .errors import NotFoundError

    return NotFoundError(message)
