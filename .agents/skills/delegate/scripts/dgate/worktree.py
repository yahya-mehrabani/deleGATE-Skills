"""Git Worktree lifecycle management (spec 13).

Worktrees provide working-directory isolation only — NOT a security sandbox
(no filesystem, network, env, or process isolation). Existing user changes in
the main working tree are never touched. Integration conflicts are explicit
failures; nothing is ever auto-resolved.
"""

import os
import subprocess

from .errors import ConflictError, NotFoundError, ValidationError
from . import ids as IDS
from .security import resolve_within


def _git(repo, *args):
    proc = subprocess.run(["git", "-C", repo] + list(args), capture_output=True,
                          text=True, timeout=120)
    return proc


def inspect(repo):
    if not os.path.isdir(os.path.join(repo, ".git")) and \
            _git(repo, "rev-parse", "--git-dir").returncode != 0:
        raise NotFoundError("not a git repository: %s" % repo)
    status = _git(repo, "status", "--porcelain")
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    dirty_entries = [ln for ln in status.stdout.splitlines() if ln.strip()]
    return {
        "repository": os.path.abspath(repo),
        "branch": branch,
        "head": head,
        "dirty": bool(dirty_entries),
        "dirty_entries": dirty_entries[:100],
    }


def worktrees_root(repo_root):
    return os.path.join(repo_root, ".agents", "delegate", "worktrees")


def create(repo, run_id, task_id, *, base=None, execution_id=None):
    """Create an isolated worktree + branch for one modifying task.

    When `execution_id` is provided (the orchestrator always provides it), the
    worktree path and branch are execution-scoped so redundant executions of
    the same task never collide on the same path or branch.
    """
    info = inspect(repo)
    if execution_id:
        rel = os.path.join(run_id, task_id, execution_id)
    else:
        rel = os.path.join(run_id, task_id)
    wt_path = resolve_within(worktrees_root(repo), rel)
    if os.path.exists(wt_path):
        raise ConflictError("worktree already exists: %s" % wt_path)
    branch = IDS.new_branch_name(run_id, task_id, execution_id)
    base_ref = base or "HEAD"
    os.makedirs(os.path.dirname(wt_path), exist_ok=True)
    ensure_gitignore(repo)
    proc = _git(repo, "worktree", "add", "-b", branch, wt_path, base_ref)
    if proc.returncode != 0:
        raise ConflictError("failed to create worktree: %s" % proc.stderr.strip())
    return {
        "worktree": wt_path,
        "branch": branch,
        "base_commit": info["head"],
        "base_branch": info["branch"],
        "baseline_dirty_main_tree": info["dirty"],
    }


def collect_diff(repo, worktree, out_path, *, base_commit=None):
    """Collect committed + uncommitted changes as a patch artifact."""
    if not os.path.isdir(worktree):
        raise NotFoundError("worktree not found: %s" % worktree)
    parts = []
    if base_commit:
        committed = _git(worktree, "diff", "--binary", "%s..HEAD" % base_commit)
        if committed.returncode == 0 and committed.stdout:
            parts.append(committed.stdout)
    uncommitted = _git(worktree, "diff", "--binary", "HEAD")
    if uncommitted.returncode == 0 and uncommitted.stdout:
        parts.append(uncommitted.stdout)
    untracked = _git(worktree, "ls-files", "--others", "--exclude-standard")
    for line in untracked.stdout.splitlines():
        if line.strip():
            # Run with cwd=worktree and a relative path so the patch header is
            # relative to the worktree root (applicable at the repo root).
            add = subprocess.run(
                ["git", "diff", "--no-index", "--binary", "--", os.devnull, line],
                cwd=worktree, capture_output=True, text=True, timeout=120)
            if add.stdout:
                parts.append(add.stdout)
    patch = "".join(parts)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(patch)
    return {"path": out_path, "bytes": len(patch.encode("utf-8")), "empty": not patch}


def integration_status(repo, worktree, base_branch=None):
    """Report whether the worktree branch has unmerged commits / dirty state."""
    branch = _git(worktree, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    dirty = bool(_git(worktree, "status", "--porcelain").stdout.strip())
    unmerged = None
    if base_branch:
        proc = _git(worktree, "rev-list", "--count", "%s..%s" % (base_branch, branch))
        unmerged = proc.stdout.strip() if proc.returncode == 0 else None
    return {"branch": branch, "dirty": dirty, "unmerged_commits": unmerged}


def integrate(repo, worktree, strategy, *, base_branch=None, approval=None,
              require_confirmation=True, patch_file=None):
    """Integrate worktree changes into the repository.

    Strategies: merge | cherry-pick | patch | manual.
    Conflicts abort cleanly and are reported as integration_conflict.
    `require_confirmation` demands an approved approval record id.
    """
    if require_confirmation and not approval:
        raise ValidationError(
            "integration requires an approved approval record (destructive operation)")
    if strategy == "manual":
        return {"strategy": "manual", "status": "deferred",
                "detail": "user-directed integration; nothing modified"}
    if strategy == "patch":
        if patch_file:
            with open(patch_file, "r", encoding="utf-8") as fh:
                patch_text = fh.read()
        else:
            import tempfile
            fd, tmp = tempfile.mkstemp(suffix=".patch")
            os.close(fd)
            collect_diff(repo, worktree, tmp)
            with open(tmp, "r", encoding="utf-8") as fh:
                patch_text = fh.read()
            os.unlink(tmp)
        if not patch_text.strip():
            return {"strategy": "patch", "status": "integration_conflict",
                    "detail": "patch is empty; nothing to apply"}
        collision = _dirty_collision(repo, patch_text)
        if collision:
            return {"strategy": "patch", "status": "integration_conflict",
                    "detail": "patch touches user-modified files: %s"
                              % ", ".join(sorted(collision)[:10])}
        check = subprocess.run(["git", "-C", repo, "apply", "--check", "--whitespace=nowarn"],
                               input=patch_text, capture_output=True, text=True)
        if check.returncode != 0:
            return {"strategy": "patch", "status": "integration_conflict",
                    "detail": check.stderr.strip()[:2000]}
        applied = subprocess.run(["git", "-C", repo, "apply", "--whitespace=nowarn"],
                                 input=patch_text, capture_output=True, text=True)
        if applied.returncode != 0:
            raise ConflictError("patch application failed: %s" % applied.stderr.strip())
        return {"strategy": "patch", "status": "applied_to_working_tree",
                "detail": "changes applied to the main working tree (uncommitted)"}
    # merge / cherry-pick
    if strategy not in ("merge", "cherry-pick"):
        raise ValidationError("unsupported integration strategy %r" % strategy)
    branch = _git(worktree, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if not branch.startswith("delegate/"):
        raise ValidationError("refusing to integrate non-delegate branch %r" % branch)
    if has_dirty_changes(repo):
        raise ConflictError(
            "main working tree has uncommitted changes; integration refused to "
            "protect existing user modifications")
    if strategy == "merge":
        proc = _git(repo, "merge", "--no-ff", "--no-edit", branch)
    else:
        head = _git(worktree, "rev-parse", "HEAD").stdout.strip()
        proc = _git(repo, "cherry-pick", head)
    if proc.returncode != 0:
        _git(repo, "merge", "--abort") if strategy == "merge" else _git(repo, "cherry-pick", "--abort")
        return {"strategy": strategy, "status": "integration_conflict",
                "detail": (proc.stderr or proc.stdout).strip()[:2000]}
    return {"strategy": strategy, "status": "integrated", "branch": branch}


def remove(repo, worktree, *, force=False):
    """Remove a worktree safely; refuses when changes would be lost."""
    if not os.path.isdir(worktree):
        return {"removed": True, "note": "worktree path no longer exists"}
    status = integration_status(repo, worktree)
    dirty_user = bool([p for p in _dirty_files(worktree)])
    if dirty_user and not force:
        raise ConflictError(
            "worktree has uncommitted changes; cleanup refused (use force only "
            "with explicit authorization after preserving a patch)")
    args = ["worktree", "remove", worktree] + (["--force"] if force else [])
    proc = _git(repo, *args)
    if proc.returncode != 0:
        raise ConflictError("failed to remove worktree: %s" % proc.stderr.strip())
    branch = status["branch"]
    if branch.startswith("delegate/"):
        merged = _git(repo, "branch", "--merged", "HEAD")
        if branch in merged.stdout.split() or status.get("unmerged_commits") in (None, "0"):
            _git(repo, "branch", "-d", branch)
        elif force:
            _git(repo, "branch", "-D", branch)
    return {"removed": True, "branch_deleted": branch}


DELEGATE_STATE_PREFIX = ".agents/delegate/"


def _dirty_files(repo):
    proc = _git(repo, "status", "--porcelain")
    files = set()
    for line in proc.stdout.splitlines():
        if len(line) > 3:
            path = line[3:].strip().strip('"')
            if path.startswith(DELEGATE_STATE_PREFIX):
                continue
            files.add(path)
    return files


def has_dirty_changes(repo):
    """Dirty check used for integration safety (ignores delegate state paths)."""
    return bool(_dirty_files(repo))


def ensure_gitignore(repo):
    """Keep delegate state/worktrees out of Git commits (spec 11.3).

    Uses .git/info/exclude (repo-local, never committed, no working-tree
    change) instead of editing the user's .gitignore.
    """
    exclude_path = os.path.join(repo, ".git", "info", "exclude")
    entries = [".agents/delegate/state/", ".agents/delegate/worktrees/"]
    try:
        with open(exclude_path, "r", encoding="utf-8") as fh:
            existing = fh.read()
    except OSError:
        existing = ""
    missing = [e for e in entries if e not in existing]
    if missing:
        os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
        with open(exclude_path, "a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write("# delegate state (managed by delegate; do not commit)\n")
            for entry in missing:
                fh.write(entry + "\n")
    return missing


def _patch_targets(patch_text):
    import re
    targets = set()
    for match in re.finditer(r"^diff --git a/(\S+)", patch_text, re.MULTILINE):
        targets.add(match.group(1))
    return targets


def _dirty_collision(repo, patch_text):
    return _dirty_files(repo) & _patch_targets(patch_text)


def list_worktrees(repo):
    proc = _git(repo, "worktree", "list", "--porcelain")
    if proc.returncode != 0:
        raise ConflictError("failed to list worktrees: %s" % proc.stderr.strip())
    entries, current = [], {}
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            if current:
                entries.append(current)
            current = {"path": line[len("worktree "): ]}
        elif line.startswith("branch "):
            current["branch"] = line[len("branch "):].replace("refs/heads/", "")
        elif line.startswith("HEAD "):
            current["head"] = line[len("HEAD "):]
        elif line == "bare":
            current["bare"] = True
    if current:
        entries.append(current)
    return [e for e in entries if e.get("path", "").find("delegate/worktrees") >= 0
            or not e.get("bare")]
