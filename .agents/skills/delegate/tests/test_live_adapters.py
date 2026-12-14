"""LIVE adapter integration against real installed CLIs.

Added 2026-12-14: previous sessions had no real agent CLIs, so every adapter
execution path was unit-tested only. This module exercises the real binaries
(claude / codex / opencode / gemini) for discovery, capability pinning,
authorization, command construction, output parsing and failure
classification. Where a full live model call is possible (opencode ships free
models that need no credentials), the test drives the REAL execution path
through the scheduler, worktree and diff collection.

Honesty rules:
- a test that cannot run on this host is SKIPPED with the reason recorded,
  never faked;
- provider-authenticated success paths (claude/codex/gemini real generation)
  are validated only up to the CLI's real auth error; the authenticated
  success path remains "unvalidated — no key" and is reported as such.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import pytest

SCRIPTS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"
)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from delegatelib import scheduler as scheduler_lib  # noqa: E402
from delegatelib.adapters import get_adapter  # noqa: E402

LIVE_TIMEOUT = 45


def _run_live(argv, cwd, timeout=LIVE_TIMEOUT):
    """Run a real CLI with OUTPUT REDIRECTED TO FILES (not pipes).

    claude/codex spawn children that inherit stdio; capturing pipes makes the
    caller wait on orphans after the parent is killed. File redirection keeps
    the harness deterministic. Returns (exit_code, stdout, stderr).
    """
    out_path = tempfile.mktemp(prefix="live-out-", suffix=".txt")
    err_path = tempfile.mktemp(prefix="live-err-", suffix=".txt")
    quoted = " ".join("'" + a.replace("'", "'\\''") + "'" for a in argv)
    script = f"timeout -s KILL {timeout} {quoted} > '{out_path}' 2> '{err_path}'"
    proc = subprocess.run(["sh", "-c", script], cwd=cwd, timeout=timeout + 15,
                          stdin=subprocess.DEVNULL)
    stdout = open(out_path, encoding="utf-8", errors="replace").read() if os.path.exists(out_path) else ""
    stderr = open(err_path, encoding="utf-8", errors="replace").read() if os.path.exists(err_path) else ""
    for p in (out_path, err_path):
        try:
            os.unlink(p)
        except OSError:
            pass
    return proc.returncode, stdout, stderr


def _git_repo():
    root = tempfile.mkdtemp(prefix="live-repo-")
    repo = os.path.join(root, "repo")
    os.makedirs(repo)
    subprocess.run(["git", "init", "-q", repo], check=True)
    subprocess.run(["git", "-C", repo, "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", repo, "config", "user.name", "T"], check=True)
    with open(os.path.join(repo, "README.md"), "w") as f:
        f.write("live integration\n")
    subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
    subprocess.run(["git", "-C", repo, "commit", "-qm", "init"], check=True)
    return repo


HAS = {
    name: shutil.which(name) for name in ("claude", "codex", "opencode", "gemini")
}


@pytest.mark.skipif(not HAS["claude"], reason="claude CLI not installed on this host")
class TestLiveClaude:
    def test_discovery_pins_real_version(self):
        adapter = get_adapter("claude")
        record = adapter.probe(force=True)
        assert record["installed"] is True
        assert record["executable"] == HAS["claude"]
        assert record["version"], "real version string must be captured"
        fresh = subprocess.run([HAS["claude"], "--version"], capture_output=True, text=True)
        assert record["version"].split()[0] == fresh.stdout.strip().split()[0]

    def test_capability_descriptor_version_aware(self):
        cap = get_adapter("claude").capability()
        assert cap["installed"] is True and cap["cli_version"]
        assert cap["execution"]["headless"] is True
        assert cap["effort"]["supported"] is False
        assert "no documented reasoning-effort argument" in " ".join(cap["limitations"])

    def test_real_error_shape_parsed_and_classified(self):
        """Live: claude 2.1.346 without auth prints a JSON result object on
        STDOUT (is_error: true, 'Not logged in') and exits 1. The parser must
        read the real shape; classification must say authentication_failure
        even though stderr is empty."""
        repo = _git_repo()
        argv, mode = get_adapter("claude").build_command("Reply with the word OK")
        assert mode == "argv"
        code, out, err = _run_live(argv, repo, timeout=40)
        parsed = get_adapter("claude").parse_output(out, err, code)
        assert parsed["status"] == "failed"
        assert parsed["structured"] is True
        assert "login" in parsed["summary"].lower() or "logged in" in parsed["summary"].lower()
        classification = get_adapter("claude").classify_error(code, err, stdout=out)
        assert classification == "authentication_failure", (
            f"real auth error must classify as authentication_failure, got {classification}")

    def test_effort_request_refused(self):
        with pytest.raises(ValueError):
            get_adapter("claude").build_command("x", effort="high")


@pytest.mark.skipif(not HAS["codex"], reason="codex CLI not installed on this host")
class TestLiveCodex:
    def test_discovery_pins_real_version(self):
        adapter = get_adapter("codex")
        record = adapter.probe(force=True)
        assert record["installed"] is True
        assert record["version"], "real version string must be captured"

    def test_effort_mapping_and_live_override_accepted(self):
        """codex 0.177.4: '-c model_reasoning_effort=xhigh' still parses (the
        -c mechanism is deprecated but documented); the CLI must reach its
        auth check rather than reject the config override."""
        adapter = get_adapter("codex")
        assert adapter.effort_cli_value("extra_high") == "xhigh"
        argv, _ = adapter.build_command("Reply OK", model=None, effort="extra_high")
        assert "-c" in argv and "model_reasoning_effort=xhigh" in argv
        repo = _git_repo()  # codex refuses directories outside a git repo
        code, out, err = _run_live(argv, repo, timeout=40)
        combined = (out + err).lower()
        assert "not logged in" in combined or "codex_api_key" in combined, (
            f"expected the real auth error (proves flags parsed), got: {combined[:300]}")
        assert "unrecognized" not in combined and "unexpected argument" not in combined
        classification = adapter.classify_error(code, err, stdout=out)
        assert classification == "authentication_failure"

    def test_unknown_effort_refused(self):
        with pytest.raises(ValueError):
            get_adapter("codex").effort_cli_value("ultra")


@pytest.mark.skipif(not HAS["gemini"], reason="gemini CLI not installed on this host")
class TestLiveGemini:
    def test_discovery_pins_real_version(self):
        record = get_adapter("gemini").probe(force=True)
        assert record["installed"] is True and record["version"]

    def test_real_auth_error_shape_and_classification(self):
        """Live: gemini 0.73.0 without auth exits 41 and names the env vars
        (GEMINI_API_KEY, GOOGLE_GENAI_USE_VERTEXAI, GOOGLE_GENAI_USE_GCA)."""
        repo = _git_repo()
        argv, mode = get_adapter("gemini").build_command("Reply with the word OK")
        assert argv[0] == "gemini" and "-p" in argv
        code, out, err = _run_live(argv, repo, timeout=40)
        assert code != 0
        combined = (out + err)
        assert "GEMINI_API_KEY" in combined or "Auth method" in combined
        classification = get_adapter("gemini").classify_error(code, err, stdout=out)
        assert classification == "authentication_failure"

    def test_effort_request_refused(self):
        with pytest.raises(ValueError):
            get_adapter("gemini").build_command("x", effort="low")


@pytest.mark.skipif(not HAS["opencode"], reason="opencode CLI not installed on this host")
def _opencode_backend_available():
    repo = _git_repo()
    try:
        code, out, err = _run_live(["opencode", "run", "Reply with the single word OK"],
                                   repo, timeout=60)
        return code == 0
    except Exception:
        return False


@pytest.mark.skipif(not HAS["opencode"], reason="opencode CLI not installed on this host")
class TestLiveOpencode:
    def test_discovery_pins_real_version(self):
        record = get_adapter("opencode").probe(force=True)
        assert record["installed"] is True and record["version"]

    def test_build_command_matches_real_interface(self):
        adapter = get_adapter("opencode")
        argv, _ = adapter.build_command("hi", model="opencode/big-pickle")
        assert argv[:2] == ["opencode", "run"] and "--model" in argv

    def test_live_execution_no_credentials_needed(self):
        """opencode 1.19.6 ships free models (default opencode/big-pickle): a
        REAL model round-trip is possible without any provider key."""
        if not _opencode_backend_available():
            pytest.skip("opencode live backend unreachable on this host", pytrace=False)
        repo = _git_repo()
        code, out, err = _run_live(["opencode", "run", "Reply with the single word OK"],
                                   repo, timeout=90)
        parsed = get_adapter("opencode").parse_output(out, err, code)
        assert parsed["status"] == "completed", f"live run failed: {err[:300]}"
        assert parsed["summary"].strip(), "real run must produce a summary"


@pytest.mark.skipif(not HAS["opencode"], reason="opencode CLI not installed on this host")
def test_live_full_stack_real_agent_worktree_diff(repo, store, fast_cfg):
    """THE vertical: real agent (opencode), real worktree, real diff.

    Authorizes opencode, creates a repo-modifying task with worktree
    isolation, executes through the scheduler against the REAL CLI, then
    requires: completed execution, worktree record, collected diff containing
    the created file. Skips honestly if the live backend is unreachable."""
    if not _opencode_backend_available():
        pytest.skip("opencode live backend unreachable on this host", pytrace=False)
    fast_cfg["execution"]["timeout_seconds"] = 180
    # authorize opencode explicitly (installation must not imply authorization)
    fast_cfg.setdefault("agents", {})["allow"] = ["opencode"]
    from delegatelib import worktree as worktree_lib

    manifest = store.create_run(request="live integration: create a file", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={
        "title": "create hello-live.txt",
        "description": (
            "Create a file named hello-live.txt in the repository root. Its exact "
            "full content must be the single line: live-ok (no trailing spaces). "
            "Do not modify any other file."
        ),
        "profiles": ["implementation"],
        "roles": ["implementer"],
        "eligible_agents": ["opencode"],
        "modifies_repo": True,
        "isolation": "worktree",
    })
    engine = scheduler_lib.RunEngine(store, fast_cfg, run_id)
    summary = engine.execute()
    executions = store.list_executions(run_id)
    assert len(executions) == 1, f"expected exactly one execution, got {len(executions)}"
    execution = executions[0]
    assert execution["agent"] == "opencode"
    assert execution["status"] == "completed", (
        f"live execution status: {execution['status']}; errors={execution.get('errors')}")
    worktree_record = execution.get("worktree") or {}
    assert worktree_record.get("path"), "worktree must be recorded for a modifying live execution"
    artifact, diff, status = worktree_lib.collect_diff(
        store, fast_cfg, run_id, execution["task_id"], execution["execution_id"], worktree_record)
    assert "hello-live.txt" in diff, f"real diff must contain the created file; diff={diff[:400]}"
    # worktree contents prove real work happened
    created = os.path.join(worktree_record["path"], "hello-live.txt")
    assert os.path.isfile(created), "the real agent must have created the file in its worktree"


def test_live_agy_adapter_still_refuses_execution():
    """agy stays discovery-only: even after this session's installs, it must
    refuse to build a command (explicit limitation, never guessed flags)."""
    adapter = get_adapter("agy")
    with pytest.raises(NotImplementedError, match="refusing to guess"):
        adapter.build_command("anything")
    cap = adapter.capability()
    assert cap["execution"]["headless"] == "unknown" or cap["installed"] is False


def test_live_installation_is_not_authorization(repo):
    """Real CLIs are now INSTALLED on this host; with allow=[mock] none of
    them may become eligible. Installation must never imply authorization."""
    from delegatelib import config as config_lib

    config = config_lib.load(repo)
    installed = []
    for agent_id in ("claude", "codex", "opencode", "gemini", "mock"):
        adapter = get_adapter(agent_id)
        if adapter.probe().get("installed"):
            installed.append(agent_id)
    assert installed, "this test requires at least one installed CLI"
    task = {"title": "x", "description": "y", "eligible_agents": None}
    eligible = scheduler_lib.eligible_agents_for(config, task, installed)
    assert "mock" in eligible
    for real in ("claude", "codex", "opencode", "gemini"):
        assert real not in eligible, f"{real} is installed but must NOT be authorized"


def test_live_capability_registry_reports_real_versions():
    from delegatelib.adapters import adapter_registry

    registry = adapter_registry()
    for agent_id in ("claude", "codex", "opencode", "gemini"):
        if HAS.get(agent_id):
            assert registry[agent_id]["installed"] is True
            assert registry[agent_id]["cli_version"], agent_id
        else:
            assert registry[agent_id]["installed"] is False
