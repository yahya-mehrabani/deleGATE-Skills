"""Git Worktree lifecycle management: inspection, isolation, diff capture, safe integration, cleanup."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from .common import Refused, RepoPaths
from .security import redact_secrets


def _git(paths: RepoPaths, *args: str, cwd: str | Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd or paths.root),
    )


def is_git_repo(paths: RepoPaths) -> bool:
    return _git(paths, "rev-parse", "--is-inside-work-tree").returncode == 0


def inspect_repository(paths: RepoPaths) -> dict[str, Any]:
    if not is_git_repo(paths):
        return {"git": False, "dirty": False, "changed_files": [], "untracked_files": []}
    porcelain = _git(paths, "status", "--porcelain").stdout.splitlines()
    changed_files: list[str] = []
    untracked_files: list[str] = []
    for line in porcelain:
        rel = line[3:].strip()
        if rel.startswith(".agents/delegate"):
            continue
        if line.startswith("??"):
            untracked_files.append(rel)
        else:
            changed_files.append(rel)
    return {
        "git": True,
        "branch": _git(paths, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip(),
        "head": _git(paths, "rev-parse", "HEAD").stdout.strip() or None,
        "dirty": bool(changed_files or untracked_files),
        "changed_files": changed_files[:100],
        "untracked_files": untracked_files[:100],
    }


def create_worktree(paths: RepoPaths, run_id: str, exec_id: str, base_ref: str = "HEAD") -> dict[str, Any]:
    if not is_git_repo(paths):
        raise Refused(
            "worktree isolation requires a git repository; set isolation to 'shared' for read-only work or initialize git"
        )
    head_r = _git(paths, "rev-parse", base_ref)
    if head_r.returncode != 0 or not head_r.stdout.strip():
        raise Refused("repository has no base commit; commit at least once before creating worktrees")

    wt_path = paths.worktrees_dir / run_id / exec_id
    branch = f"delegate/{run_id}/{exec_id}"
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    res = _git(paths, "worktree", "add", "-b", branch, str(wt_path), base_ref)
    if res.returncode != 0:
        raise Refused(f"git worktree add failed: {res.stderr.strip()}")
    return {
        "path": str(wt_path),
        "branch": branch,
        "base": head_r.stdout.strip(),
    }


def collect_worktree_diff(
    paths: RepoPaths,
    worktree: dict[str, Any],
    artifacts_dir: Path,
    *,
    max_patch_bytes: int = 10 * 1024 * 1024,
) -> dict[str, Any]:
    wt_dir = Path(worktree["path"])
    if not wt_dir.is_dir():
        return {"exists": False, "patch_path": None, "diff_stat": "worktree missing", "changed_paths": []}

    _git(paths, "add", "-A", cwd=wt_dir)
    diff_p = _git(paths, "diff", "--cached", "--binary", worktree["base"], cwd=wt_dir)
    stat_p = _git(paths, "diff", "--cached", "--stat", worktree["base"], cwd=wt_dir)
    names_p = _git(paths, "diff", "--cached", "--name-only", worktree["base"], cwd=wt_dir)
    commits_p = _git(paths, "rev-list", "--count", f"{worktree['base']}..HEAD", cwd=wt_dir)

    patch_text, redacted = redact_secrets(diff_p.stdout)
    truncated = False
    raw_bytes = patch_text.encode("utf-8", errors="replace")
    if len(raw_bytes) > max_patch_bytes:
        patch_text = raw_bytes[:max_patch_bytes].decode("utf-8", errors="replace") + "\n# [PATCH TRUNCATED BY BUDGET]\n"
        truncated = True

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    patch_file = artifacts_dir / "changes.patch"
    patch_file.write_text(patch_text, encoding="utf-8")

    stat_lines = [ln for ln in stat_p.stdout.strip().splitlines() if ln.strip()]
    changed_paths = [ln.strip() for ln in names_p.stdout.splitlines() if ln.strip()]
    try:
        commit_count = int(commits_p.stdout.strip() or "0")
    except ValueError:
        commit_count = 0

    return {
        "exists": True,
        "patch_path": patch_file,
        "redacted": redacted,
        "truncated": truncated,
        "diff_stat": stat_lines[-1] if stat_lines else "no changes",
        "changed_paths": changed_paths,
        "commit_count": commit_count,
    }


def _commit_pending_worktree_changes(paths: RepoPaths, worktree: dict[str, Any], message: str) -> None:
    wt_dir = Path(worktree["path"])
    if not _git(paths, "status", "--porcelain", cwd=wt_dir).stdout.strip():
        return
    _git(paths, "add", "-A", cwd=wt_dir)
    cm = _git(
        paths,
        "-c",
        "user.name=Delegate Orchestrator",
        "-c",
        "user.email=delegate@local",
        "commit",
        "-m",
        message,
        cwd=wt_dir,
    )
    if cm.returncode != 0:
        raise Refused(f"failed committing worktree changes before integration: {cm.stderr.strip()}")


def integrate_worktree(
    paths: RepoPaths,
    execution: dict[str, Any],
    task: dict[str, Any],
    *,
    strategy: str = "merge",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Safely integrate a verified worktree using merge, cherry-pick, patch, or manual review."""
    if task["verification"]["status"] != "accepted":
        raise Refused(
            f"cannot integrate task {task['task_id']}: verification status is {task['verification']['status']!r}, must be 'accepted'"
        )
    wt = execution.get("worktree")
    if not wt or not Path(wt["path"]).is_dir():
        raise Refused(f"execution {execution['execution_id']} has no active worktree directory to integrate")

    wt_dir = Path(wt["path"])
    # Check changed files against dirty user modifications in main working tree
    _git(paths, "add", "-A", cwd=wt_dir)
    changed = [ln.strip() for ln in _git(paths, "diff", "--cached", "--name-only", wt["base"], cwd=wt_dir).stdout.splitlines() if ln.strip()]
    if not changed:
        return {"status": "no_changes", "strategy": strategy, "changed_files": [], "conflicts": []}

    baseline = inspect_repository(paths)
    dirty_set = set(baseline.get("changed_files") or []) | set(baseline.get("untracked_files") or [])
    collisions = sorted(set(changed) & dirty_set)
    if collisions:
        raise Refused(
            f"main working tree has uncommitted user modifications colliding with incoming files: {collisions}. "
            "Preserve user changes first instead of overwriting."
        )

    if strategy == "manual":
        return {
            "status": "manual_review_required",
            "strategy": "manual",
            "branch": wt["branch"],
            "worktree_path": wt["path"],
            "changed_files": changed,
            "conflicts": [],
        }

    if strategy == "patch":
        patch_diff = _git(paths, "diff", "--cached", "--binary", wt["base"], cwd=wt_dir).stdout
        chk = subprocess.run(
            ["git", "apply", "--check", "-"],
            input=patch_diff,
            capture_output=True,
            text=True,
            cwd=str(paths.root),
        )
        if chk.returncode != 0:
            return {
                "status": "conflict",
                "strategy": "patch",
                "changed_files": changed,
                "conflicts": [chk.stderr.strip() or "git apply --check failed"],
            }
        if dry_run:
            return {"status": "dry_run_ok", "strategy": "patch", "changed_files": changed, "conflicts": []}
        app = subprocess.run(
            ["git", "apply", "-"],
            input=patch_diff,
            capture_output=True,
            text=True,
            cwd=str(paths.root),
        )
        if app.returncode != 0:
            return {
                "status": "conflict",
                "strategy": "patch",
                "changed_files": changed,
                "conflicts": [app.stderr.strip() or "git apply failed"],
            }
        return {"status": "integrated", "strategy": "patch", "changed_files": changed, "conflicts": []}

    # Merge or cherry-pick require commits on the worktree branch
    _commit_pending_worktree_changes(paths, wt, f"delegate: task {task['task_id']} ({execution['execution_id']})")
    commits = [c for c in _git(paths, "rev-list", "--reverse", f"{wt['base']}..{wt['branch']}").stdout.splitlines() if c.strip()]
    if not commits:
        return {"status": "no_changes", "strategy": strategy, "changed_files": [], "conflicts": []}

    if strategy == "merge":
        # Perform dry check via --no-commit --no-ff if dry_run, else merge --no-ff
        cmd = ["merge", "--no-ff"]
        if dry_run:
            cmd.append("--no-commit")
        else:
            cmd.extend(["-m", f"Merge delegate task {task['task_id']} ({execution['execution_id']})"])
        cmd.append(wt["branch"])
        m = _git(paths, *cmd)
        if m.returncode != 0:
            conflicts = [ln[3:].strip() for ln in _git(paths, "status", "--porcelain").stdout.splitlines() if ln[:2] in ("UU", "AA", "DD", "AU", "UA", "DU", "UD")]
            _git(paths, "merge", "--abort")
            return {
                "status": "conflict",
                "strategy": "merge",
                "changed_files": changed,
                "conflicts": conflicts or [m.stderr.strip() or m.stdout.strip()],
            }
        if dry_run:
            _git(paths, "merge", "--abort")
            return {"status": "dry_run_ok", "strategy": "merge", "changed_files": changed, "conflicts": []}
        return {
            "status": "integrated",
            "strategy": "merge",
            "branch": wt["branch"],
            "head": _git(paths, "rev-parse", "HEAD").stdout.strip(),
            "changed_files": changed,
            "conflicts": [],
        }

    if strategy == "cherry-pick":
        if dry_run:
            # Verify via merge-tree if supported, or no-commit cherry-pick + abort
            cp = _git(paths, "cherry-pick", "--no-commit", *commits)
            if cp.returncode != 0:
                _git(paths, "cherry-pick", "--abort")
                _git(paths, "reset")
                return {
                    "status": "conflict",
                    "strategy": "cherry-pick",
                    "changed_files": changed,
                    "conflicts": [cp.stderr.strip() or cp.stdout.strip()],
                }
            _git(paths, "reset", "--merge")
            return {"status": "dry_run_ok", "strategy": "cherry-pick", "changed_files": changed, "conflicts": []}

        cp = _git(paths, "cherry-pick", *commits)
        if cp.returncode != 0:
            conflicts = [ln[3:].strip() for ln in _git(paths, "status", "--porcelain").stdout.splitlines() if ln[:2] in ("UU", "AA", "DD")]
            _git(paths, "cherry-pick", "--abort")
            return {
                "status": "conflict",
                "strategy": "cherry-pick",
                "changed_files": changed,
                "conflicts": conflicts or [cp.stderr.strip() or cp.stdout.strip()],
            }
        return {
            "status": "integrated",
            "strategy": "cherry-pick",
            "commits": commits,
            "head": _git(paths, "rev-parse", "HEAD").stdout.strip(),
            "changed_files": changed,
            "conflicts": [],
        }

    raise Refused(f"unsupported integration strategy: {strategy!r}")


def cleanup_worktree(
    paths: RepoPaths,
    run_dir: Path,
    execution: dict[str, Any],
    *,
    approved: str | None = None,
) -> dict[str, Any]:
    wt = execution.get("worktree")
    if not wt or not Path(wt["path"]).is_dir():
        return {"action": "none"}

    dirty = bool(_git(paths, "status", "--porcelain", cwd=wt["path"]).stdout.strip())
    has_unmerged_commits = (
        bool(_git(paths, "log", "--oneline", f"{wt['base']}..{wt['branch']}").stdout.strip())
        and _git(paths, "merge-base", "--is-ancestor", wt["branch"], "HEAD").returncode != 0
    )
    integrated = (execution.get("integration") or {}).get("status") == "integrated"
    patch_saved = (run_dir / "artifacts" / execution["execution_id"] / "changes.patch").is_file()

    if (dirty or (has_unmerged_commits and not integrated)) and not approved:
        reason = (
            "unmerged work remains in worktree/branch; patch is saved. Integrate first or pass --approved"
            if patch_saved
            else "unpreserved work in worktree (run collect-results first or pass --approved)"
        )
        return {"action": "kept", "execution_id": execution["execution_id"], "reason": reason}

    rm = _git(paths, "worktree", "remove", "--force", wt["path"])
    if rm.returncode != 0:
        return {"action": "error", "execution_id": execution["execution_id"], "error": rm.stderr.strip()}

    if not (dirty or (has_unmerged_commits and not integrated)) or approved:
        _git(paths, "branch", "-D" if approved else "-d", wt["branch"])
    return {"action": "removed", "execution_id": execution["execution_id"]}
