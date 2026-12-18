"""Shared test helpers: isolated repos, config, and mock-agent enabling."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

def _find_skill_scripts():
    """Locate the dgate package whether tests sit inside the skill tree or at
    a repository root (both layouts are supported)."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, "..", "scripts"),                       # tests inside skill
        os.path.join(here, "..", ".agents", "skills", "delegate", "scripts"),  # repo-root tests
    ]
    for candidate in candidates:
        candidate = os.path.abspath(candidate)
        if os.path.isdir(os.path.join(candidate, "dgate")):
            return candidate
    raise RuntimeError("cannot locate dgate package from tests directory")


SKILL_SCRIPTS = _find_skill_scripts()
DELEGATE_CLI = os.path.join(SKILL_SCRIPTS, "delegate")

if SKILL_SCRIPTS not in sys.path:
    sys.path.insert(0, SKILL_SCRIPTS)

os.environ.setdefault("DELEGATE_ENABLE_MOCK", "1")


def make_git_repo():
    """Create a scratch git repository with one commit."""
    root = tempfile.mkdtemp(prefix="dgtest-")
    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=root, check=True)
    with open(os.path.join(root, "README.md"), "w") as fh:
        fh.write("test repo\n")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=root, check=True)
    return root


def write_config(repo_root, **overrides):
    cfg = {"version": 1}
    cfg.update(overrides)
    agents_dir = os.path.join(repo_root, ".agents")
    os.makedirs(agents_dir, exist_ok=True)
    with open(os.path.join(agents_dir, "delegate.json"), "w") as fh:
        json.dump(cfg, fh)
    return cfg


def write_plan(repo_root, plan):
    path = os.path.join(repo_root, "plan.json")
    with open(path, "w") as fh:
        json.dump(plan, fh)
    return path


def base_plan(**task_overrides):
    task = {
        "id": "T1",
        "description": "test task",
        "profile": "implementation",
        "roles": ["implementer"],
        "eligible_agents": ["mock"],
        "mode": "single",
        "isolation": "worktree",
    }
    task.update(task_overrides)
    return {"schema_version": "1.0", "request": "test request", "risk": "low",
            "tasks": [task]}


def components(repo_root, config_path=None):
    from dgate import state as S
    from dgate.config import load_config
    from dgate.orchestrator import Orchestrator
    cfg, diagnostics = load_config(repo_root, config_path)
    assert cfg is not None, diagnostics
    store = S.StateStore(repo_root)
    orch = Orchestrator(repo_root, cfg, store, os.path.dirname(SKILL_SCRIPTS))
    return cfg, store, orch


def run_cli(repo_root, *args, expect_code=0):
    """Run the delegate CLI as a subprocess and return (code, stdout_json, stderr)."""
    env = dict(os.environ)
    env.setdefault("DELEGATE_ENABLE_MOCK", "1")
    proc = subprocess.run(
        [sys.executable, DELEGATE_CLI, "--repo-root", repo_root] + list(args),
        capture_output=True, text=True, env=env, timeout=120)
    stdout = None
    if proc.stdout.strip():
        try:
            stdout = json.loads(proc.stdout)
        except json.JSONDecodeError:
            stdout = None
    if expect_code is not None:
        assert proc.returncode == expect_code, (
            "exit %s != %s\nstdout: %s\nstderr: %s"
            % (proc.returncode, expect_code, proc.stdout[:2000], proc.stderr[:2000]))
    return proc.returncode, stdout, proc.stderr


class DelegateTestCase(unittest.TestCase):
    """Base: isolated git repo per test."""

    def setUp(self):
        self.repo = make_git_repo()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
