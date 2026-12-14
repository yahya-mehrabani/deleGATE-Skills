import json
import os
import subprocess
import sys

import pytest

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from delegatelib import config as config_lib  # noqa: E402
from delegatelib.state import Store  # noqa: E402


def run_cli(args, repo_root, expect_code=0):
    completed = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, "delegate"), "--repo-root", repo_root, *args],
        capture_output=True, text=True, timeout=180,
    )
    assert completed.returncode == expect_code, (
        f"cli {args} exited {completed.returncode} (expected {expect_code})\n"
        f"stderr: {completed.stderr[-2000:]}"
    )
    if completed.stdout.strip():
        return json.loads(completed.stdout)
    return {}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "T"], check=True)
    (root / "README.md").write_text("demo\n")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "init"], check=True)
    # Authorize the mock agent by default for tests
    agents_dir = root / ".agents"
    agents_dir.mkdir(exist_ok=True)
    (agents_dir / "delegate.yaml").write_text(
        "version: 1\nagents:\n  allow: [mock]\nexecution:\n  max_parallel: 3\n  timeout_seconds: 120\n"
    )
    return str(root)


@pytest.fixture
def store(repo):
    return Store(repo)


@pytest.fixture
def cfg(repo):
    return config_lib.load(repo)


@pytest.fixture
def fast_cfg(repo):
    config = config_lib.load(repo)
    config["execution"]["timeout_seconds"] = 60
    config["execution"]["max_parallel"] = 4
    config["delegation"]["require_plan_approval"] = "auto"
    return config


def make_run(repo, request_text="test run", mode="single", cli=True):
    if cli:
        return run_cli(["create-run", "--request", request_text, "--mode", mode], repo)["run_id"]
    store = Store(repo)
    return store.create_run(request=request_text, mode=mode)["run_id"]


def add_task(repo, run_id, title="t", description="", extra=None, cli=True):
    args = ["add-task", "--run", run_id, "--title", title, "--description", description,
            "--agent", "mock"]
    if cli:
        return run_cli(args + (extra or []), repo)
    raise NotImplementedError
