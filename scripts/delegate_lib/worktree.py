"""Git worktree lifecycle. Repository hooks are never run by Delegate's own Git calls."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .util import DelegateError, delegate_home, sha256_bytes

EXCHANGE = ".delegate-exchange"
EXCLUDE = f":(exclude,top){EXCHANGE}"


def git(cwd, *args, check=True, input_bytes=None):
    argv = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.quotepath=off", "-c", "commit.gpgsign=false", *args]
    proc = subprocess.run(argv, cwd=str(cwd), capture_output=True, input=input_bytes)
    if check and proc.returncode != 0:
        raise DelegateError("git_failed", f"git {args[0]}: {proc.stderr.decode(errors='replace').strip()}")
    return proc


def text(cwd, *args, check=True) -> str:
    return git(cwd, *args, check=check).stdout.decode("utf-8", errors="replace").strip()


def inspect(root: Path) -> dict:
    head = text(root, "rev-parse", "--verify", "-q", "HEAD", check=False) or None
    status = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout.decode(errors="replace")
    entries = [e for e in status.split("\0") if len(e) > 3 and e[2] == " "]
    return {"head": head, "branch": text(root, "rev-parse", "--abbrev-ref", "HEAD", check=False) if head else None,
            "modified": [e[3:] for e in entries if not e.startswith("??")],
            "untracked": [e[3:] for e in entries if e.startswith("??")]}


def path_for(root: Path, run_id: str, execution_id: str) -> Path:
    return delegate_home() / "worktrees" / sha256_bytes(str(root).encode())[:12] / run_id / execution_id


def create(root: Path, path: Path, branch: str, base: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    git(root, "worktree", "add", "-q", "-b", branch, str(path), base)


def apply_patches(path: Path, patches: list) -> str:
    """Stack accepted dependency patches and commit them, so this task's diff stays its own."""
    for task_id, patch in patches:
        proc = git(path, "apply", "--index", "--3way", "--whitespace=nowarn", str(patch), check=False)
        if proc.returncode != 0:
            raise DelegateError("integration_conflict",
                                f"Changes from task {task_id} conflict: {proc.stderr.decode(errors='replace').strip()}")
    if patches and git(path, "diff", "--cached", "--quiet", check=False).returncode != 0:
        git(path, "-c", "user.name=Delegate", "-c", "user.email=delegate@localhost", "commit", "-q",
            "--no-verify", "-m", "delegate: dependency changes")
    return text(path, "rev-parse", "HEAD")


def collect_diff(path: Path, base: str):
    """(patch bytes, changed files), including anything the agent committed itself."""
    git(path, "add", "-A", "--", ".", EXCLUDE)
    patch = git(path, "diff", "--cached", "--binary", "--no-ext-diff", base, "--", ".", EXCLUDE).stdout
    names = git(path, "diff", "--cached", "--name-only", "-z", base, "--", ".", EXCLUDE).stdout
    return patch, [n for n in names.decode(errors="replace").split("\0") if n]


def commit_staged(path: Path, message: str) -> str:
    if git(path, "diff", "--cached", "--quiet", check=False).returncode != 0:
        git(path, "-c", "user.name=Delegate", "-c", "user.email=delegate@localhost", "commit", "-q",
            "--no-verify", "-m", message)
    return text(path, "rev-parse", "HEAD")


def fingerprint(root: Path, is_git: bool):
    """Detect writes by an execution that was supposed to be read-only in a shared tree."""
    if not is_git:
        return None
    state = inspect(root)
    blob = git(root, "diff", "--binary", "--no-ext-diff", check=False).stdout
    blob += git(root, "diff", "--binary", "--no-ext-diff", "--cached", check=False).stdout
    for name in state["untracked"]:
        try:
            info = (root / name).stat()
            blob += f"{name}:{info.st_size}:{info.st_mtime_ns};".encode()
        except OSError:
            pass
    return sha256_bytes(blob + repr((state["head"], state["modified"])).encode())


def patch_files(root: Path, patch: Path) -> list:
    out = git(root, "apply", "--numstat", "-z", str(patch)).stdout.decode(errors="replace")
    return [chunk.split("\t")[-1] for chunk in out.split("\0") if "\t" in chunk]


def remove(root: Path, path: Path, branch: str = None) -> None:
    if path.exists():
        git(root, "worktree", "remove", "--force", str(path))
    git(root, "worktree", "prune")
    if branch:
        git(root, "branch", "-D", branch, check=False)
