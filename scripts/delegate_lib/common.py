"""Shared constants, IDs, atomic file I/O, path safety, and repo resolution."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent.parent.parent
SCHEMA_VERSION = "1.0"

EFFORTS = ("low", "medium", "high", "extra_high")
RUNTIMES = ("auto", "headless", "herdr")
DELEGATION_MODES = ("auto", "single", "parallel", "redundant")
WRITE_PROFILES = {"implementation", "bug_fix", "refactoring", "testing", "documentation"}

ACTIVE_EXEC = {"created", "starting", "submitted", "running", "blocked"}
TERMINAL_EXEC = {"completed", "failed", "timed_out", "cancelled", "orphaned"}
EXEC_TRANSITIONS: dict[str, set[str]] = {
    "created": {"starting", "failed", "cancelled"},
    "starting": {"submitted", "failed", "cancelled", "timed_out", "orphaned"},
    "submitted": {"running", "completed", "failed", "cancelled", "timed_out", "blocked", "orphaned"},
    "running": {"blocked", "completed", "failed", "timed_out", "cancelled", "orphaned"},
    "blocked": {"running", "completed", "failed", "timed_out", "cancelled", "orphaned"},
    "completed": set(),
    "failed": set(),
    "timed_out": set(),
    "cancelled": set(),
    "orphaned": set(),
}

TASK_TERMINAL = {"completed", "failed", "cancelled"}
TASK_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"ready", "blocked", "cancelled"},
    "ready": {"running", "blocked", "cancelled"},
    "running": {"blocked", "completed", "failed", "cancelled"},
    "blocked": {"running", "ready", "pending", "failed", "cancelled"},
    "completed": set(),
    "failed": set(),
    "cancelled": set(),
}

FAILURE_CATEGORIES = (
    "startup_failure",
    "authentication_failure",
    "permission_denied",
    "timeout",
    "process_crash",
    "invalid_configuration",
    "dependency_failure",
    "result_validation_failure",
    "integration_conflict",
    "runtime_unavailable",
)


class Refused(Exception):
    """Raised when an operation is invalid or refused by policy."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.details = details or {}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{ts}-{uuid.uuid4().hex[:6]}"


def log_diag(msg: str) -> None:
    print(msg, file=sys.stderr)


def emit_json(obj: Any, code: int = 0) -> None:
    json.dump(obj, sys.stdout, indent=2, sort_keys=False)
    sys.stdout.write("\n")
    sys.exit(code)


def atomic_write_text(path: str | Path, text: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.{uuid.uuid4().hex[:4]}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, p)


def atomic_write_json(path: str | Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, sort_keys=False) + "\n")


def read_json(path: str | Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_inside(base: str | Path, target: str | Path) -> bool:
    """Return True iff target resolves inside (or equal to) base."""
    try:
        base_res = Path(base).resolve()
        target_res = Path(target).resolve()
    except OSError:
        return False
    return base_res == target_res or base_res in target_res.parents


def resolve_repo_root(cwd: str | Path | None = None) -> Path:
    base = Path(cwd).resolve() if cwd else Path.cwd().resolve()
    override = os.environ.get("DELEGATE_REPO_ROOT")
    if override:
        return Path(override).resolve()
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            cwd=base,
            timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            return Path(r.stdout.strip()).resolve()
    except Exception:
        pass
    return base


class RepoPaths:
    """Computed workspace-local paths for a repository root."""

    def __init__(self, root: str | Path | None = None):
        self.root = resolve_repo_root(root)
        self.agents_dir = self.root / ".agents"
        self.config_path = self.agents_dir / "delegate.yaml"
        self.delegate_dir = self.agents_dir / "delegate"
        self.runs_dir = self.delegate_dir / "state" / "runs"
        self.worktrees_dir = self.delegate_dir / "worktrees"
        self.prompts_dir = self.delegate_dir / "prompts"
        self.roles_dir = self.delegate_dir / "roles"
        self.profiles_dir = self.delegate_dir / "profiles"

    def ensure_gitignore(self) -> None:
        self.delegate_dir.mkdir(parents=True, exist_ok=True)
        gi = self.delegate_dir / ".gitignore"
        desired = {"state/", "worktrees/", "prompts/"}
        if gi.exists():
            existing = {line.strip() for line in gi.read_text(encoding="utf-8").splitlines() if line.strip()}
            if desired.issubset(existing):
                return
            merged = existing | desired
            atomic_write_text(gi, "\n".join(sorted(merged)) + "\n")
        else:
            atomic_write_text(gi, "state/\nworktrees/\nprompts/\n")
