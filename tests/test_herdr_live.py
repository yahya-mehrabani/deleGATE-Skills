"""LIVE Herdr session-control integration tests (herdr 0.9.5).

These tests start a real headless herdr server, drive a real pane, and tear
everything down again. They exercise the Runtime Contract section 6.4 guards
against a live session, not mocked output:

- explicit opt-in (`runtimes.herdr.authorized: true`) is refused otherwise;
- current-session control requires HERDR_ENV=1;
- bare `herdr` (the TUI) is never executed; `herdr --help` is the only
  discovery command and `herdr --session <name> server` is the documented
  headless mode;
- pane/workspace identifiers are read from real command output, never
  invented;
- delegate never issues `herdr server stop`; teardown is session-scoped
  (`herdr session stop <own-name>`), so a user-owned server could never be
  stopped by these tests even if one existed.

Isolation: every test class uses its own HERDR_CONFIG_PATH (temp dir) and its
own named session, so no user configuration or user session is touched. The
only server ever stopped is the one this module started.

Each class skips honestly (with the concrete blocker) when the herdr CLI is
absent or a live session cannot be started in the current environment.
"""

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from helpers import SKILL_SCRIPTS  # noqa: E402

if SKILL_SCRIPTS not in sys.path:
    sys.path.insert(0, SKILL_SCRIPTS)

from dgate.errors import AuthorizationError  # noqa: E402
from dgate.runtimes import base as RT  # noqa: E402
from dgate.runtimes import selection as RTSEL  # noqa: E402

HERDR = shutil.which("herdr")
SESSION = "dg-live-%s" % (os.getpid() % 100000)
HERDR_RUNTIME_SOURCE = os.path.join(os.path.dirname(RT.__file__), "herdr.py")


def herdr_argv(*args):
    return [HERDR, "--session", SESSION] + list(args)


def server_running(timeout=15):
    proc = subprocess.run(herdr_argv("status", "server", "--json"),
                          capture_output=True, text=True, timeout=timeout)
    try:
        return bool(json.loads(proc.stdout or "{}").get("running"))
    except ValueError:
        return False


class HerdrLiveTestCase(unittest.TestCase):
    """Base: one isolated live headless herdr server per test class."""

    @classmethod
    def setUpClass(cls):
        if HERDR is None:
            raise unittest.SkipTest("herdr CLI not installed; live session "
                                    "control unvalidated")
        cls.config_dir = tempfile.mkdtemp(prefix="dg-herdr-live-")
        cls._old_config_env = os.environ.get("HERDR_CONFIG_PATH")
        os.environ["HERDR_CONFIG_PATH"] = os.path.join(cls.config_dir,
                                                       "config.toml")
        os.environ["HERDR_ENV"] = "1"
        cls.workspace_id = None
        cls._start_server()

    @classmethod
    def _start_server(cls):
        proc = subprocess.Popen([HERDR, "--session", SESSION, "server"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True)
        cls.server_proc = proc
        deadline = time.time() + 30
        while time.time() < deadline:
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                raise unittest.SkipTest(
                    "herdr session could not start in this environment "
                    "(exit %s): %s" % (proc.returncode, out.strip()[:300]))
            try:
                if server_running():
                    return
            except (OSError, subprocess.TimeoutExpired):
                pass
            time.sleep(0.5)
        raise unittest.SkipTest(
            "herdr session did not become running within 30s in this "
            "environment (no TTY or backend unavailable)")

    @classmethod
    def tearDownClass(cls):
        # Session-scoped teardown only: never `herdr server stop`.
        if cls.workspace_id:
            subprocess.run(herdr_argv("workspace", "close", cls.workspace_id),
                           capture_output=True, text=True, timeout=30)
        subprocess.run(herdr_argv("session", "stop", SESSION),
                       capture_output=True, text=True, timeout=60)
        subprocess.run(herdr_argv("session", "delete", SESSION),
                       capture_output=True, text=True, timeout=30)
        if cls._old_config_env is None:
            os.environ.pop("HERDR_CONFIG_PATH", None)
        else:
            os.environ["HERDR_CONFIG_PATH"] = cls._old_config_env
        shutil.rmtree(cls.config_dir, ignore_errors=True)

    def herdr(self, *args, timeout=60):
        return subprocess.run(herdr_argv(*args), capture_output=True,
                              text=True, timeout=timeout)

    def authorized_config(self):
        return {"runtime": "herdr",
                "runtimes": {"herdr": {"authorized": True}}}


class PaneMixin(object):
    """Helpers for panes created from REAL command output."""

    def create_workspace(self):
        proc = self.herdr("workspace", "create", "--cwd", self.config_dir,
                          "--label", "dg-live", "--no-focus")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        result = json.loads(proc.stdout)["result"]
        type(self).workspace_id = result["workspace"]["workspace_id"]
        return result["root_pane"]["pane_id"]

    def ensure_pane(self):
        if not type(self).workspace_id:
            return self.create_workspace()
        listing = self.herdr("pane", "list", "--workspace",
                             type(self).workspace_id)
        self.assertEqual(listing.returncode, 0, listing.stdout + listing.stderr)
        text = json.dumps(json.loads(listing.stdout))
        match = re.search(r"(w\d+:p\d+)", text)
        self.assertIsNotNone(match, "no pane id in real pane list output")
        return match.group(1)


class TestHerdrLiveGuards(HerdrLiveTestCase):
    """Section 6.4 guards against a live herdr installation."""

    def test01_server_is_live(self):
        self.assertTrue(server_running())
        status = self.herdr("status", "server", "--json")
        payload = json.loads(status.stdout)
        self.assertTrue(payload["running"])
        self.assertEqual(payload.get("session"), SESSION)

    def test02_opt_in_guard_refuses_without_authorized(self):
        herdr_runtime = RT.build_registry()["herdr"]
        with self.assertRaises(AuthorizationError) as ctx:
            herdr_runtime.requirements_error({"runtimes": {}})
        self.assertIn("authorized", str(ctx.exception))
        self.assertIn("opt-in", str(ctx.exception))
        with self.assertRaises(AuthorizationError):
            RTSEL.select_runtime({"runtime": "herdr", "runtimes": {}}, "opencode")

    def test03_current_session_control_requires_herdr_env(self):
        herdr_runtime = RT.build_registry()["herdr"]
        cfg = self.authorized_config()
        self.assertTrue(herdr_runtime.is_authorized(cfg))
        with mock.patch.dict(os.environ):
            os.environ.pop("HERDR_ENV", None)
            with self.assertRaises(AuthorizationError) as ctx:
                RTSEL.check_current_session_control(cfg, "herdr")
            self.assertIn("HERDR_ENV=1", str(ctx.exception))
        # Restoring HERDR_ENV=1 clears the guard.
        RTSEL.check_current_session_control(cfg, "herdr")

    def test04_bare_herdr_and_server_stop_are_never_invoked(self):
        herdr_runtime = RT.build_registry()["herdr"]
        text = herdr_runtime.help_text()
        self.assertIn("Usage:", text)
        with open(HERDR_RUNTIME_SOURCE, "r", encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn('"server", "stop"', source)
        self.assertNotIn("'server', 'stop'", source)
        self.assertIn('"--help"', source)

    def test05_cancel_without_template_is_conservative(self):
        herdr_runtime = RT.build_registry()["herdr"]
        execution = {"execution_id": "exec-live-cancel", "process": {}}
        outcome = herdr_runtime.cancel(execution, self.authorized_config())
        self.assertEqual(outcome["outcome"], "unknown")
        self.assertIn("cancel_command", outcome["reason"])

    def test06_start_requires_template_and_real_pane_id(self):
        herdr_runtime = RT.build_registry()["herdr"]
        cfg = self.authorized_config()
        execution = {"execution_id": "exec-live-x", "agent_id": "opencode"}
        with self.assertRaises(Exception) as ctx:
            herdr_runtime.start(execution, {}, "/tmp/prompt.md", cfg, mock.Mock())
        self.assertIn("start_command", str(ctx.exception))
        cfg["runtimes"]["herdr"]["start_command"] = \
            "herdr --session %s pane run {pane_id} /bin/sh {prompt_file}" % SESSION
        with self.assertRaises(Exception) as ctx:
            herdr_runtime.start(execution, {}, "/tmp/prompt.md", cfg, mock.Mock())
        self.assertIn("pane_id", str(ctx.exception))

    def test07_start_refuses_when_not_authorized_even_with_templates(self):
        # Regression (found by live testing): the opt-in guard must fire even
        # when start templates are fully configured.
        herdr_runtime = RT.build_registry()["herdr"]
        cfg = {"runtime": "herdr", "runtimes": {"herdr": {
            "start_command": "herdr --session %s pane run {pane_id} x" % SESSION,
            "pane_id": "w1:p1"}}}
        with self.assertRaises(AuthorizationError):
            herdr_runtime.start({"execution_id": "exec-live-noauth",
                                 "agent_id": "opencode"}, {},
                                "/tmp/prompt.md", cfg, mock.Mock())


class TestHerdrLiveSession(HerdrLiveTestCase, PaneMixin):
    """Live pane lifecycle: create from real output, run, capture, teardown."""

    def test01_pane_ids_come_from_real_output(self):
        pane_id = self.create_workspace()
        self.assertRegex(type(self).workspace_id, r"^w\d+$")
        self.assertRegex(pane_id, r"^w\d+:p\d+$")
        listing = self.herdr("pane", "list", "--workspace",
                             type(self).workspace_id)
        self.assertIn(pane_id, listing.stdout)

    def test02_pane_run_and_capture(self):
        pane_id = self.ensure_pane()
        marker = "DELEGATE-HERDR-LIVE-%s" % secrets.token_hex(4)
        run = self.herdr("pane", "run", pane_id, "echo", marker)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        wait = self.herdr("pane", "wait-output", pane_id,
                          "--regex", r"(?m)^%s$" % marker,
                          "--timeout", "15000")
        self.assertEqual(wait.returncode, 0, wait.stdout + wait.stderr)
        payload = json.loads(wait.stdout)
        self.assertEqual(payload["result"]["matched_line"], marker)
        read = self.herdr("pane", "read", pane_id, "--lines", "10",
                          "--format", "text")
        self.assertIn(marker, read.stdout)

    def test03_runtime_start_template_executes_in_live_pane(self):
        herdr_runtime = RT.build_registry()["herdr"]
        pane_id = self.ensure_pane()
        prompt = os.path.join(self.config_dir, "task.sh")
        marker = "DELEGATE-HERDR-TEMPLATE-OK"
        with open(prompt, "w") as fh:
            fh.write("echo %s\n" % marker)
        cfg = self.authorized_config()
        cfg["runtimes"]["herdr"].update({
            "start_command": "herdr --session %s pane run {pane_id} "
                             "/bin/sh {prompt_file}" % SESSION,
            "status_command": "herdr --session %s pane read {pane_id} "
                              "--lines 20 --format text" % SESSION,
            "pane_id": pane_id,
        })
        execution = {"execution_id": "exec-live-template",
                     "agent_id": "opencode", "warnings": []}
        store = mock.Mock()
        store.run_dir.return_value = self.config_dir
        updates = herdr_runtime.start(execution, {}, prompt, cfg, store)
        self.assertEqual(updates["status"], "submitted")
        self.assertTrue(updates["process"]["herdr"])
        self.assertEqual(updates["process"]["pane_id"], pane_id)
        # The recorded template argv must actually work against the live pane.
        proc = subprocess.run(updates["argv"], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        wait = self.herdr("pane", "wait-output", pane_id,
                          "--regex", r"(?m)^%s$" % marker,
                          "--timeout", "15000")
        self.assertEqual(wait.returncode, 0, wait.stdout + wait.stderr)
        raw, normalized, _detail = herdr_runtime.poll(execution, cfg, store)
        self.assertIn(marker, raw.get("raw_status", ""))
        self.assertIn(normalized, ("unknown", "completed", "running", "blocked"))

    def test04_teardown_leaves_no_orphans(self):
        pane_id = self.ensure_pane()
        close = self.herdr("workspace", "close", type(self).workspace_id)
        self.assertEqual(close.returncode, 0, close.stdout + close.stderr)
        type(self).workspace_id = None
        gone = self.herdr("pane", "get", pane_id)
        self.assertNotEqual(gone.returncode, 0,
                            "pane still exists after workspace close")
        stop = self.herdr("session", "stop", SESSION)
        self.assertIn("stopped", stop.stdout)
        delete = self.herdr("session", "delete", SESSION)
        self.assertIn("deleted", delete.stdout)
        deadline = time.time() + 15
        running = True
        while time.time() < deadline:
            running = server_running()
            if not running:
                break
            time.sleep(0.5)
        self.assertFalse(running, "session server still running after teardown")
        listing = self.herdr("session", "list")
        self.assertNotRegex(listing.stdout, r"^%s\s" % re.escape(SESSION))


@unittest.skipUnless(shutil.which("opencode"),
                     "opencode CLI not installed; agent-in-pane unvalidated")
class TestHerdrLiveRealAgent(HerdrLiveTestCase, PaneMixin):
    """A real coding agent (opencode, free provider model) executing INSIDE a
    live herdr pane, driven end to end and captured through the pane."""

    def test01_real_agent_inside_live_pane(self):
        pane_id = self.create_workspace()
        run = self.herdr("pane", "run", pane_id,
                         "opencode", "run", "-m",
                         "opencode/nemotron-3.5-lightning-free",
                         "Reply with exactly the word: pong",
                         timeout=90)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        wait = self.herdr("pane", "wait-output", pane_id,
                          "--regex", r"(?m)^pong$",
                          "--timeout", "180000", timeout=200)
        self.assertEqual(wait.returncode, 0, wait.stdout + wait.stderr)
        payload = json.loads(wait.stdout)
        self.assertEqual(payload["result"]["matched_line"], "pong")


if __name__ == "__main__":
    unittest.main()
