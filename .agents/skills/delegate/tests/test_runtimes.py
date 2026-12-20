"""Runtime tests: selection, strict behavior, herdr opt-in, headless lifecycle."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from helpers import DelegateTestCase, base_plan, write_plan, components  # noqa: E402

from dgate.errors import AuthorizationError, RuntimeErrorError  # noqa: E402
from dgate.runtimes import base as R  # noqa: E402
from dgate.runtimes import selection as RTSEL  # noqa: E402


def cfg_runtime(runtime, **extra):
    cfg = {"runtime": runtime,
           "security": {"environment_policy": "allowlist"},
           "execution": {"timeout_seconds": 60, "termination_grace_seconds": 1,
                         "max_parallel": 2, "isolation": "worktree"},
           "agents": {"allow": ["mock"], "config": {}, "max_concurrency": {}}}
    cfg.update(extra)
    return cfg


class TestRuntimeSelection(unittest.TestCase):
    def test_auto_selects_headless(self):
        runtime_id, reason, fallback = RTSEL.select_runtime(cfg_runtime("auto"), "mock")
        self.assertEqual(runtime_id, "headless")
        self.assertIsNone(fallback)

    def test_strict_headless_unavailable_fails(self):
        cfg = cfg_runtime("headless")
        with mock.patch("shutil.which", side_effect=lambda name: None):
            with self.assertRaises(RuntimeErrorError):
                RTSEL.select_runtime(cfg, "mock")

    def test_strict_herdr_requires_opt_in(self):
        cfg = cfg_runtime("herdr")
        with self.assertRaises(AuthorizationError):
            RTSEL.select_runtime(cfg, "mock")

    def test_strict_herdr_unavailable_fails_not_falls_back(self):
        cfg = cfg_runtime("herdr", runtimes={"herdr": {"authorized": True}})
        with mock.patch("shutil.which", side_effect=lambda name: None):
            with self.assertRaises(RuntimeErrorError):
                RTSEL.select_runtime(cfg, "mock")

    def test_auto_fallback_to_herdr_recorded(self):
        cfg = cfg_runtime("auto", runtimes={"herdr": {"authorized": True}})
        def fake_which(name):
            return None if name == "python3" else "/usr/bin/%s" % name
        with mock.patch("shutil.which", side_effect=fake_which):
            runtime_id, reason, fallback = RTSEL.select_runtime(cfg, "mock")
        self.assertEqual(runtime_id, "herdr")
        self.assertEqual(fallback, "headless")

    def test_current_session_control_requires_herdr_env(self):
        cfg = cfg_runtime("herdr", runtimes={"herdr": {"authorized": True}})
        old = os.environ.pop("HERDR_ENV", None)
        try:
            with self.assertRaises(AuthorizationError):
                RTSEL.check_current_session_control(cfg, "herdr")
            os.environ["HERDR_ENV"] = "1"
            RTSEL.check_current_session_control(cfg, "herdr")
        finally:
            if old is not None:
                os.environ["HERDR_ENV"] = old
            else:
                os.environ.pop("HERDR_ENV", None)


class _FakeProc(object):
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class TestHerdrRuntime(unittest.TestCase):
    """Herdr runtime contract tests against a scripted fake CLI.

    These verify the deterministic safety invariants (argv-only invocation,
    opt-in + HERDR_ENV enforcement, real-ID parsing, uncertainty handling).
    They are NOT live Herdr verification; the descriptor reports verified:
    false until validated on a host with a real Herdr server.
    """

    def setUp(self):
        self.herdr = R.build_registry()["herdr"]

    @staticmethod
    def _auth_cfg(**herdr_extra):
        herdr_cfg = {"authorized": True}
        herdr_cfg.update(herdr_extra)
        return cfg_runtime("herdr", runtimes={"herdr": herdr_cfg})

    def _store_and_execution(self, agent_id="codex"):
        store = mock.Mock()
        store.run_dir.return_value = "/tmp/dg-run"
        store.repo_root = "/tmp/dg-repo"
        execution = {"execution_id": "exec-1", "run_id": "run-1",
                     "agent_id": agent_id, "working_dir": "/tmp/dg-repo",
                     "warnings": []}
        return store, execution

    # -- authorization ---------------------------------------------------------

    def test_not_authorized_by_default(self):
        self.assertFalse(self.herdr.is_authorized(cfg_runtime("herdr")))

    def test_authorization_requires_explicit_config(self):
        self.assertTrue(self.herdr.is_authorized(self._auth_cfg()))

    def test_start_refuses_when_not_authorized(self):
        # Regression: requirements_error must RAISE, never return quietly.
        cfg = self._auth_cfg()
        cfg["runtimes"]["herdr"]["authorized"] = False
        store, execution = self._store_and_execution()
        with self.assertRaises(AuthorizationError):
            self.herdr.start(execution, {}, "/tmp/p.md", cfg, store)

    def test_start_refuses_without_herdr_env(self):
        """Session control requires HERDR_ENV=1 (spec 6.4)."""
        old = os.environ.pop("HERDR_ENV", None)
        try:
            cfg = self._auth_cfg()
            store, execution = self._store_and_execution()
            with mock.patch("shutil.which", return_value="/usr/bin/herdr"):
                with self.assertRaises(AuthorizationError) as ctx:
                    self.herdr.start(execution, {}, "/tmp/p.md", cfg, store)
            self.assertIn("HERDR_ENV", str(ctx.exception))
        finally:
            if old is not None:
                os.environ["HERDR_ENV"] = old

    def test_bare_herdr_is_never_executed(self):
        """Empty argv would launch the interactive TUI; run_herdr refuses."""
        with self.assertRaises(RuntimeErrorError) as ctx:
            self.herdr.run_herdr([])
        self.assertIn("bare", str(ctx.exception))

    def test_help_never_runs_bare_herdr(self):
        captured = {}

        def fake_run(argv, **kwargs):
            captured["argv"] = argv
            return _FakeProc(stdout="usage: herdr ...\n")

        with mock.patch("shutil.which", return_value="/usr/bin/herdr"), \
                mock.patch("subprocess.run", side_effect=fake_run):
            self.herdr.help_text()
        self.assertEqual(captured["argv"], ["/usr/bin/herdr", "--help"])

    def test_herdr_commands_use_argv_arrays_not_shell(self):
        """No shell=True, no /bin/sh -c, no command templates anywhere."""
        import inspect
        import dgate.runtimes.herdr as herdr_module
        source = inspect.getsource(herdr_module)
        # The literal argv fragment a shell invocation would need:
        self.assertNotIn('"sh", "-c"', source)
        self.assertNotIn('"-c", "sh"', source)
        self.assertNotIn("shell=True", source)
        self.assertNotIn("command_template", source)
        self.assertNotIn("start_command", source)

    # -- fake CLI lifecycle ------------------------------------------------------

    def _fake_herdr_script(self, *, omit_ids=False, fail_pane_run=False,
                           pane_run_timeout=False, read_state="working",
                           fail_workspace_create=False):
        """Build a fake `herdr` executable emitting realistic JSON."""
        import stat
        import tempfile
        import textwrap
        script_dir = tempfile.mkdtemp(prefix="fakeherdr-")
        script = os.path.join(script_dir, "herdr")
        body = textwrap.dedent("""
            import json, sys, os
            args = sys.argv[1:]
            if args[:1] == ["--help"]:
                print("usage: herdr <subcommand> ...")
                sys.exit(0)
            if args[:2] == ["status", "server"]:
                print(json.dumps({"running": True, "session": "x"}))
                sys.exit(0)
            if args[:2] == ["workspace", "create"]:
                if %(fail_workspace_create)r:
                    print("workspace create refused", file=sys.stderr)
                    sys.exit(1)
                ws = {"workspace_id": "w7", "label": "delegate-x"}
                root = {"pane_id": "w7:p1"}
                if %(omit_ids)r:
                    ws, root = {}, {}
                print(json.dumps({"result": {"workspace": ws,
                                             "root_pane": root}}))
                sys.exit(0)
            if args[:2] == ["pane", "run"]:
                if %(pane_run_timeout)r:
                    sys.exit(124)
                if %(fail_pane_run)r:
                    print("pane run refused", file=sys.stderr)
                    sys.exit(1)
                sys.exit(0)
            if args[:2] == ["pane", "read"]:
                if %(read_state)r == "json-result":
                    print('{"status": "completed", "summary": "done"}')
                else:
                    print("agent working...")
                sys.exit(0)
            if args[:2] == ["workspace", "close"]:
                sys.exit(0)
            sys.exit(2)
        """) % {"omit_ids": omit_ids, "fail_pane_run": fail_pane_run,
                "pane_run_timeout": pane_run_timeout,
                "read_state": read_state,
                "fail_workspace_create": fail_workspace_create}
        with open(script, "w") as fh:
            fh.write("#!/usr/bin/env python3\n" + body)
        os.chmod(script, os.stat(script).st_mode | stat.S_IEXEC)
        return script_dir

    def _with_fake_path(self, fake_dir, fn):
        old_env = os.environ.get("HERDR_ENV")
        old_path = os.environ.get("PATH")
        os.environ["HERDR_ENV"] = "1"
        os.environ["PATH"] = fake_dir + os.pathsep + (old_path or "")
        try:
            return fn()
        finally:
            if old_env is None:
                os.environ.pop("HERDR_ENV", None)
            else:
                os.environ["HERDR_ENV"] = old_env
            os.environ["PATH"] = old_path

    def _start_with_fake(self, fake_dir, cfg=None, agent_id="codex"):
        cfg = cfg or self._auth_cfg()
        store, execution = self._store_and_execution(agent_id=agent_id)
        os.makedirs(store.run_dir.return_value, exist_ok=True)

        def run():
            prompt = os.path.join(store.run_dir.return_value, "prompt.md")
            with open(prompt, "w") as fh:
                fh.write("do the task")
            return self.herdr.start(execution, {}, prompt, cfg, store)
        updates = self._with_fake_path(fake_dir, run)
        return updates, store, execution

    def test_start_records_real_ids_from_output(self):
        fake_dir = self._fake_herdr_script()
        updates, _store, _execution = self._start_with_fake(fake_dir)
        ref = updates["runtime_ref"]
        self.assertEqual(ref["workspace_id"], "w7")
        self.assertEqual(ref["pane_id"], "w7:p1")
        self.assertTrue(ref["delegate_created_workspace"])
        self.assertFalse(ref["submission_uncertain"])
        self.assertTrue(updates["argv"][0].endswith("herdr"))
        self.assertNotIn("sh", updates["argv"])

    def test_start_refuses_to_invent_missing_ids(self):
        fake_dir = self._fake_herdr_script(omit_ids=True)
        with self.assertRaises(RuntimeErrorError) as ctx:
            self._start_with_fake(fake_dir)
        self.assertIn("refusing to invent", str(ctx.exception))

    def test_workspace_create_failure_is_fatal(self):
        fake_dir = self._fake_herdr_script(fail_workspace_create=True)
        with self.assertRaises(RuntimeErrorError) as ctx:
            self._start_with_fake(fake_dir)
        self.assertIn("workspace create failed", str(ctx.exception))

    def test_pane_run_failure_keeps_workspace_and_raises(self):
        fake_dir = self._fake_herdr_script(fail_pane_run=True)
        with self.assertRaises(RuntimeErrorError) as ctx:
            self._start_with_fake(fake_dir)
        self.assertIn("pane run failed", str(ctx.exception))
        self.assertIn("kept for inspection", str(ctx.exception))

    def test_pane_run_timeout_marks_submission_uncertain(self):
        # run_herdr returns None on subprocess.TimeoutExpired; a timeout never
        # proves the command did not start, so the runtime must record
        # submission uncertainty instead of failing the start.
        fake_dir = self._fake_herdr_script()
        real_run = self.herdr.run_herdr

        def timed_out_run(args, *, timeout=30):
            if args[:2] == ["pane", "run"]:
                return None  # simulated subprocess.TimeoutExpired
            return real_run(args, timeout=timeout)

        cfg = self._auth_cfg()
        store, execution = self._store_and_execution()
        os.makedirs(store.run_dir.return_value, exist_ok=True)

        def run():
            prompt = os.path.join(store.run_dir.return_value, "prompt.md")
            with open(prompt, "w") as fh:
                fh.write("task")
            with mock.patch.object(self.herdr, "run_herdr",
                                   side_effect=timed_out_run):
                return self.herdr.start(execution, {}, prompt, cfg, store)
        updates = self._with_fake_path(fake_dir, run)
        self.assertTrue(updates["runtime_ref"]["submission_uncertain"])
        self.assertIn("uncertain", " ".join(updates["warnings"]))

    def test_start_refuses_agent_without_headless_support(self):
        fake_dir = self._fake_herdr_script()
        with self.assertRaises(RuntimeErrorError) as ctx:
            self._start_with_fake(fake_dir, agent_id="antigravity")
        # antigravity is discovery-only; the runtime must refuse, naming the agent.
        self.assertIn("cannot run in a Herdr pane", str(ctx.exception))
        self.assertIn("antigravity", str(ctx.exception))

    # -- poll / cancel / cleanup ---------------------------------------------

    def test_poll_detects_adapter_parsed_completion(self):
        fake_dir = self._fake_herdr_script(read_state="json-result")
        updates, store, execution = self._start_with_fake(fake_dir, agent_id="mock")
        execution = dict(execution, runtime_ref=updates["runtime_ref"])

        def run():
            return self.herdr.poll(execution, self._auth_cfg(), store)
        _updates, normalized, payload = self._with_fake_path(fake_dir, run)
        self.assertEqual(normalized, "completed")
        self.assertEqual(payload["parsed"]["status"], "completed")

    def test_poll_unknown_state_stays_unknown(self):
        fake_dir = self._fake_herdr_script(read_state="working")
        updates, store, execution = self._start_with_fake(fake_dir)
        execution = dict(execution, runtime_ref=updates["runtime_ref"])

        def run():
            return self.herdr.poll(execution, self._auth_cfg(), store)
        _updates, normalized, payload = self._with_fake_path(fake_dir, run)
        self.assertEqual(normalized, "unknown")
        self.assertIsNone(payload["parsed"])

    def test_cancel_is_conservative_without_verified_interrupt(self):
        fake_dir = self._fake_herdr_script()
        updates, store, execution = self._start_with_fake(fake_dir)
        execution = dict(execution, runtime_ref=updates["runtime_ref"])

        def run():
            return self.herdr.cancel(execution, self._auth_cfg())
        outcome = self._with_fake_path(fake_dir, run)
        self.assertEqual(outcome["outcome"], "unknown")
        self.assertIn("reconcile", outcome["reason"])

    def test_cancel_unknown_without_session_control(self):
        cfg = self._auth_cfg()
        execution = {"execution_id": "exec-1", "process": {"pane_id": "p1"}}
        old = os.environ.pop("HERDR_ENV", None)
        try:
            outcome = self.herdr.cancel(execution, cfg)
            self.assertEqual(outcome["outcome"], "unknown")
        finally:
            if old is not None:
                os.environ["HERDR_ENV"] = old

    def test_cleanup_never_closes_foreign_workspaces(self):
        cfg = self._auth_cfg()
        execution = {"runtime_ref": {"workspace_id": "w-user",
                                     "delegate_created_workspace": False}}
        old = os.environ.get("HERDR_ENV")
        os.environ["HERDR_ENV"] = "1"
        try:
            result = self.herdr.cleanup_runtime_resources(execution, cfg,
                                                          approved=False)
            self.assertEqual(result["cleaned"], [])
            self.assertIn("explicit approval", result["kept"][0]["reason"])
        finally:
            if old is None:
                os.environ.pop("HERDR_ENV", None)
            else:
                os.environ["HERDR_ENV"] = old

    def test_cleanup_requires_herdr_env(self):
        cfg = self._auth_cfg()
        execution = {"runtime_ref": {"workspace_id": "w7",
                                     "delegate_created_workspace": True}}
        old = os.environ.pop("HERDR_ENV", None)
        try:
            result = self.herdr.cleanup_runtime_resources(execution, cfg)
            self.assertEqual(result["cleaned"], [])
            self.assertIn("HERDR_ENV", result["kept"][0]["reason"])
        finally:
            if old is not None:
                os.environ["HERDR_ENV"] = old

    def test_descriptor_reports_unverified_lifecycle(self):
        descriptor = self.herdr.descriptor(self._auth_cfg())
        self.assertIn("verified: false", " ".join(descriptor["limitations"]))


class TestHeadlessLifecycle(DelegateTestCase):
    def execute_simple(self):
        import json
        cfg, store, orch = components(self.repo)
        plan_path = write_plan(self.repo, base_plan())
        with open(plan_path) as fh:
            plan = json.load(fh)
        run = orch.create_run_from_plan("test", plan)
        return cfg, store, orch, run

    def test_end_to_end_single_task(self):
        cfg, store, orch, run = self.execute_simple()
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["tasks"][0]["status"], "completed")
        execution = store.list_executions(run["run_id"])[0]
        self.assertEqual(execution["status"], "completed")
        result = store.get_result(run["run_id"], execution["execution_id"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["agent"], "mock")
        self.assertEqual(result["runtime"], "headless")
        events = store.read_events(run["run_id"])
        types = {e["event_type"] for e in events}
        self.assertIn("process_started", types)
        self.assertIn("artifact_collected", types)

    def test_effective_model_recorded(self):
        import json
        cfg, store, orch = components(self.repo)
        plan = base_plan(requested_model="mock-deep", requested_effort="high")
        plan_path = write_plan(self.repo, plan)
        with open(plan_path) as fh:
            plan = json.load(fh)
        run = orch.create_run_from_plan("test", plan)
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        execution = store.list_executions(run["run_id"])[0]
        self.assertEqual(execution["requested_model"], "mock-deep")
        self.assertEqual(execution["effective_model"], "mock-deep")
        self.assertEqual(execution["effective_effort"], "high")

    def test_failing_task_classified(self):
        import json
        cfg, store, orch = components(self.repo)
        plan = base_plan(description="@@MOCK_FAIL please fail")
        plan_path = write_plan(self.repo, plan)
        with open(plan_path) as fh:
            plan = json.load(fh)
        run = orch.create_run_from_plan("test", plan)
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        self.assertEqual(summary["status"], "failed")
        execution = store.list_executions(run["run_id"])[0]
        self.assertEqual(execution["status"], "failed")
        self.assertEqual(execution["failure_class"], "process_crash")
        result = store.get_result(run["run_id"], execution["execution_id"])
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["requires_human_review"])

    def test_timeout_enforced(self):
        import json
        cfg, store, orch = components(self.repo)
        cfg["execution"]["timeout_seconds"] = 1
        plan = base_plan(description="@@MOCK_HANG_SECONDS=10 hang")
        plan_path = write_plan(self.repo, plan)
        with open(plan_path) as fh:
            plan = json.load(fh)
        run = orch.create_run_from_plan("test", plan)
        summary = orch.execute(run["run_id"], poll_interval=0.2)
        execution = store.list_executions(run["run_id"])[0]
        self.assertEqual(execution["status"], "timed_out")
        self.assertEqual(execution["failure_class"], "timeout")
        self.assertIn(execution["cancellation"]["outcome"],
                      ("terminated", "not_running", "termination_initiated", "unknown"))
        events = store.read_events(run["run_id"])
        self.assertTrue(any(e["event_type"] == "execution_timed_out" for e in events))

    def test_duplicate_execution_prevented(self):
        import json
        cfg, store, orch = components(self.repo)
        plan_path = write_plan(self.repo, base_plan(
            description="@@MOCK_HANG_SECONDS=5 slow"))
        with open(plan_path) as fh:
            plan = json.load(fh)
        run = orch.create_run_from_plan("test", plan)
        orch.begin(run["run_id"])
        orch.execute(run["run_id"], wait=False)
        active = orch.active_executions(run["run_id"])
        self.assertEqual(len(active), 1)
        from dgate.errors import ConflictError
        with self.assertRaises(ConflictError):
            store.add_execution(run["run_id"], __import__("dgate.state", fromlist=["make_execution"]).make_execution(
                run["run_id"], active[0]["task_id"], "mock", "headless"))
        orch.cancel_run(run["run_id"])


if __name__ == "__main__":
    unittest.main()
