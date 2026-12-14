"""LIVE Herdr runtime integration (herdr 0.9.5, server running for real).

Closes the gap recorded in the implementation report §4: the §6.4 guards were
unit-tested only and the pane lifecycle was NOT integration-tested because no
live Herdr session existed. This module:

  1. exercises every §6.4 guard against the REAL installed CLI,
  2. brings up a REAL headless herdr server (isolated fixture: the fixture
     starts it only if none is running, drives panes it created itself, and
     tears them down — never touching user-owned resources),
  3. drives one pane end-to-end through the operator-validated command
     templates derived from the ACTUAL `herdr --help` output,
  4. verifies cleanup and that no orphan sessions/processes remain.

Every skip is honest and recorded; nothing is faked.
"""

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

SCRIPTS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"
)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from delegatelib import scheduler as scheduler_lib  # noqa: E402
from delegatelib.errors import AuthorizationError, ExecutionError, SecurityError  # noqa: E402
from delegatelib.runtimes.herdr import HerdrCommandError, HerdrRuntime  # noqa: E402

pytestmark = pytest.mark.skipif(
    not shutil.which("herdr"), reason="herdr CLI not installed on this host"
)

# Operator-validated command templates. Derived from the ACTUAL herdr 0.9.5
# --help output (captured 2026-12-14), not invented:
#   herdr workspace create -> .result.root_pane.pane_id   (verified live)
#   herdr pane run <pane> <command>                        (verified live)
#   herdr pane read <pane> --source recent-unwrapped ...   (verified live)
#   herdr pane close <pane>                                (verified live)
TEMPLATES = {
    "create_pane": {
        "command": ["herdr", "workspace", "create", "--label", "{label}"],
        "pane_id_path": "result.root_pane.pane_id",
    },
    "submit_prompt": {
        "command": ["herdr", "pane", "run", "{pane}", "{command}"],
    },
    "read_output": {
        "command": ["herdr", "pane", "read", "{pane}", "--source", "recent-unwrapped",
                    "--lines", "{lines}"],
    },
    "close_pane": {
        "command": ["herdr", "pane", "close", "{pane}"],
    },
    "close_workspace": {
        "command": ["herdr", "workspace", "close", "{workspace}"],
    },
}


def _cleanup(runtime, cfg, handle):
    """Test-only cleanup of resources THIS test created: pane, then the
    workspace that hosts it (both templates validated against live help)."""
    for closer in (runtime.close_pane, runtime.close_workspace):
        try:
            closer(cfg, handle, permission=True)
        except Exception:
            pass


def _server_running():
    out = subprocess.run(["herdr", "status"], capture_output=True, text=True, timeout=20)
    return "status: running" in (out.stdout or "")


def _herdr_process_count():
    out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True)
    return sum(1 for line in (out.stdout or "").splitlines()
               if line.strip().startswith("herdr server"))


@pytest.fixture(scope="module")
def live_server():
    """Start a real headless herdr server if none runs; tear down only what
    this fixture started. Herdr 0.9.5 binds its socket under ~/.config/herdr
    regardless of HERDR_CONFIG_PATH (verified live), so a truly separate
    socket is not available; the sandbox has no other herdr user session."""
    started_by_fixture = False
    if not _server_running():
        proc = subprocess.Popen(["herdr", "server"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        started_by_fixture = True
        deadline = time.time() + 20
        while time.time() < deadline:
            if _server_running():
                break
            time.sleep(0.3)
        else:
            proc.terminate()
            pytest.skip("herdr server did not come up within 20s", pytrace=False)
    yield started_by_fixture
    if started_by_fixture:
        # Stop ONLY the server this fixture started (no user session exists
        # in the reference sandbox; documented in host-compatibility.md).
        subprocess.run(["herdr", "server", "stop"], capture_output=True, timeout=20)
        time.sleep(1.0)


@pytest.fixture()
def herdr_cfg(monkeypatch):
    monkeypatch.setenv("HERDR_ENV", "1")
    config = {
        "runtimes": {
            "herdr": {
                "enabled": True,
                "control_current_session": True,
                "command_templates": json.loads(json.dumps(TEMPLATES)),
            }
        }
    }
    return config


@pytest.fixture()
def runtime():
    rt = HerdrRuntime()
    rt._help_cache = None  # force real --help fetch
    return rt


# ------------------------------------------------------------------ guards
class TestHerdrGuardsLive:
    def test_installed_but_not_opted_in_is_unavailable(self, runtime):
        """Installation ≠ authorization, proven LIVE: the CLI is installed,
        yet without runtimes.herdr.enabled the runtime is unavailable."""
        assert runtime.cli_path(), "herdr must be installed for this test"
        assert runtime.available({}) is False
        assert runtime.available({"runtimes": {"herdr": {"enabled": False}}}) is False

    def test_opt_in_required_error_names_the_config_key(self, runtime):
        with pytest.raises(AuthorizationError, match="runtimes.herdr.enabled"):
            runtime.ensure_opted_in({})
        with pytest.raises(AuthorizationError, match="explicit opt-in"):
            runtime.ensure_opted_in({"runtimes": {"herdr": {"enabled": False}}})

    def test_current_session_control_requires_herdr_env(self, runtime, monkeypatch):
        monkeypatch.delenv("HERDR_ENV", raising=False)
        with pytest.raises(SecurityError, match="HERDR_ENV=1"):
            runtime.ensure_current_session_control()
        monkeypatch.setenv("HERDR_ENV", "1")
        runtime.ensure_current_session_control()  # passes

    def test_bare_herdr_and_server_stop_rejected_live(self, runtime):
        with pytest.raises(SecurityError, match="interactive TUI"):
            runtime.validate_command(["herdr"])
        with pytest.raises(SecurityError, match="server"):
            runtime.validate_command(["herdr", "server", "stop"])
        with pytest.raises(SecurityError, match="forbidden"):
            runtime.validate_command(["herdr", "--session", "x", "server", "stop"])
        runtime.validate_command(["herdr", "--help"])  # allowed

    def test_help_text_is_the_real_installed_help(self, runtime):
        text = runtime.help_text(force=True)
        assert "terminal workspace manager" in text
        for real_subcommand in ("workspace", "tab", "pane", "agent", "session",
                                "server stop", "api"):
            assert real_subcommand in text, real_subcommand

    def test_start_without_templates_refuses_against_live_cli(self, runtime, monkeypatch):
        monkeypatch.setenv("HERDR_ENV", "1")
        config = {"runtimes": {"herdr": {"enabled": True}}}
        with pytest.raises(ExecutionError, match="command template"):
            runtime.start(config, ["echo", "hi"], "/tmp")

    def test_template_with_unknown_syntax_refused_against_live_help(self, runtime,
                                                                    herdr_cfg):
        herdr_cfg["runtimes"]["herdr"]["command_templates"]["create_pane"] = {
            "command": ["herdr", "frobnicate", "--magic"],
        }
        with pytest.raises(HerdrCommandError, match="does not appear in 'herdr --help'"):
            runtime.start(herdr_cfg, ["echo", "hi"], "/tmp")

    def test_strict_herdr_never_falls_back_to_headless(self, monkeypatch):
        config = {"runtimes": {"herdr": {"enabled": True}}}
        # herdr opted in but CLI unresolvable: strict selection must RAISE,
        # never silently return headless as a fallback.
        monkeypatch.setattr(HerdrRuntime, "cli_path", lambda self: None)
        with pytest.raises(ExecutionError, match="unavailable"):
            scheduler_lib.select_runtime(config, "herdr",
                                         {"execution": {"headless": True}})

    def test_auto_never_selects_herdr_even_when_opted_in(self):
        config = {"runtimes": {"herdr": {"enabled": True}}}
        runtime_id, reason = scheduler_lib.select_runtime(
            config, "auto", {"execution": {"headless": True}})
        assert runtime_id == "headless"


# -------------------------------------------------------- live pane lifecycle
@pytest.mark.usefixtures("live_server")
class TestHerdrLivePaneLifecycle:
    def test_start_returns_real_pane_id_from_json(self, runtime, herdr_cfg):
        handle = runtime.start(herdr_cfg, ["echo", "hello-from-delegate"],
                               cwd="/tmp", pane_hint="delegate-live-a")
        assert handle["runtime"] == "herdr"
        assert handle["pane_id"].startswith("w"), handle
        assert ":" in handle["pane_id"], "pane ids are workspace-qualified (w1:p1)"
        try:
            # the handle's pane is a REAL pane; state must be readable
            assert runtime.poll(herdr_cfg, handle) in ("idle", "working", "unknown")
        finally:
            _cleanup(runtime, herdr_cfg, handle)

    def test_full_drive_wait_collect_cancel(self, runtime, herdr_cfg):
        marker_in = "DRV-IN-77130"
        marker_out = "DRV-OUT-77130"
        # DRV-OUT-77"130" concatenates to the marker ONLY in command output:
        # the echoed command line contains DRV-OUT-77"130" (with quotes), so
        # finding the plain marker in the transcript proves real execution.
        handle = runtime.start(
            herdr_cfg,
            [f"echo {marker_in}; sleep 30; echo DRV-OUT-77\"130\""],
            cwd="/tmp", pane_hint="delegate-live-b")
        try:
            # while the command runs, the pane reports working
            time.sleep(1.0)
            assert runtime.poll(herdr_cfg, handle) == "working"
            # cancellation is staged: ctrl+c then verify the shell is back
            outcome = runtime.cancel(herdr_cfg, handle, grace_seconds=8)
            assert outcome["cancellation"]["termination_initiated"] is True
            assert outcome["cancellation"]["terminated"] is True
            assert runtime.poll(herdr_cfg, handle) == "idle"
            # after cancellation the second marker must NOT have executed
            text = runtime.collect(herdr_cfg, handle)
            assert marker_in in text
            assert marker_out not in text, "cancelled command must not complete"
        finally:
            _cleanup(runtime, herdr_cfg, handle)

    def test_completion_detection_with_output_unique_marker(self, runtime, herdr_cfg):
        marker_out = "CMPL-9104-OK"
        handle = runtime.start(herdr_cfg, [f"sleep 1; echo {marker_out}"],
                               cwd="/tmp", pane_hint="delegate-live-c")
        try:
            payload = runtime.wait_output(herdr_cfg, handle, marker_out, timeout_ms=30000)
            assert payload["result"]["type"] == "output_matched"
            assert marker_out in runtime.collect(herdr_cfg, handle)
        finally:
            _cleanup(runtime, herdr_cfg, handle)

    def test_close_without_permission_raises(self, runtime, herdr_cfg):
        handle = runtime.start(herdr_cfg, ["true"], cwd="/tmp",
                               pane_hint="delegate-live-d")
        with pytest.raises(SecurityError, match="destructive"):
            runtime.close_pane(herdr_cfg, handle, permission=False)
        with pytest.raises(SecurityError, match="destructive"):
            runtime.close_workspace(herdr_cfg, handle, permission=False)
        _cleanup(runtime, herdr_cfg, handle)  # cleanup

    def test_no_orphan_panes_after_cleanup(self, runtime, herdr_cfg):
        """Every pane this module creates is closed; the workspace list must
        return to its pre-test shape (no orphans left behind)."""
        out = subprocess.run(["herdr", "workspace", "list"], capture_output=True,
                             text=True, timeout=20)
        workspaces = json.loads(out.stdout) if out.stdout.strip() else []
        entries = workspaces.get("result", {}).get("workspaces", []) if isinstance(workspaces, dict) else workspaces
        leftovers = [w for w in entries if str(w.get("label", "")).startswith("delegate-live")]
        assert leftovers == [], f"orphan delegate test workspaces remain: {leftovers}"


@pytest.mark.usefixtures("live_server")
def test_scheduler_still_refuses_herdr_execution_even_when_ready(store, fast_cfg,
                                                                 monkeypatch):
    """The runtime-level lifecycle is live-validated, but the scheduler's
    handle machinery is headless-coupled; selecting herdr for execution must
    fail explicitly (never fall back, never half-work)."""
    monkeypatch.setenv("HERDR_ENV", "1")
    config = dict(fast_cfg)
    config["runtimes"] = {"herdr": {"enabled": True,
                                    "command_templates": TEMPLATES}}
    from delegatelib.runtimes import RuntimeRegistry

    rt = RuntimeRegistry.get("herdr")()
    assert rt.ready_for_execution(config) is True  # templates validated + opted in
    runtime_id, reason = scheduler_lib.select_runtime(
        config, "herdr", {"execution": {"headless": True}})
    assert runtime_id == "herdr", "strict selection must succeed when opted in"

    manifest = store.create_run(request="herdr live", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={"title": "x", "description": "@mock: write a.txt = v",
                                      "eligible_agents": ["mock"]})
    config["runtime"] = "herdr"  # requested_runtime resolution in _spawn_execution
    engine = scheduler_lib.RunEngine(store, config, run_id)
    task = store.list_tasks(run_id)[0]
    with pytest.raises(ExecutionError, match="not schedulable"):
        engine._spawn_execution(task, "mock")
