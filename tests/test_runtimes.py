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


class TestHerdrSafety(unittest.TestCase):
    def setUp(self):
        self.herdr = R.build_registry()["herdr"]

    def test_not_authorized_by_default(self):
        self.assertFalse(self.herdr.is_authorized(cfg_runtime("herdr")))

    def test_authorization_requires_explicit_config(self):
        cfg = cfg_runtime("herdr", runtimes={"herdr": {"authorized": True}})
        self.assertTrue(self.herdr.is_authorized(cfg))

    def test_start_refuses_without_templates(self):
        cfg = cfg_runtime("herdr", runtimes={"herdr": {"authorized": True}})
        with mock.patch("shutil.which", return_value="/usr/bin/herdr"):
            execution = {"execution_id": "exec-1", "run_id": "run-1", "agent_id": "codex"}
            with self.assertRaises(RuntimeErrorError) as ctx:
                self.herdr.start(execution, {}, "/tmp/p.md", cfg, mock.Mock())
            self.assertIn("start_command", str(ctx.exception))

    def test_start_refuses_invented_pane_ids(self):
        cfg = cfg_runtime("herdr", runtimes={
            "herdr": {"authorized": True, "start_command": "herdr send {pane_id}"}})
        with mock.patch("shutil.which", return_value="/usr/bin/herdr"):
            execution = {"execution_id": "exec-1", "run_id": "run-1", "agent_id": "codex"}
            with self.assertRaises(RuntimeErrorError) as ctx:
                self.herdr.start(execution, {}, "/tmp/p.md", cfg, mock.Mock())
            self.assertIn("pane_id", str(ctx.exception))

    def test_start_refuses_when_not_authorized_even_with_templates(self):
        # Regression (found by live herdr testing): requirements_error used to
        # RETURN the AuthorizationError instead of raising it, so a start with
        # fully configured templates would bypass the opt-in guard.
        cfg = cfg_runtime("herdr", runtimes={"herdr": {
            "start_command": "herdr send {pane_id}", "pane_id": "w1:p1"}})
        with mock.patch("shutil.which", return_value="/usr/bin/herdr"):
            execution = {"execution_id": "exec-1", "run_id": "run-1", "agent_id": "codex"}
            with self.assertRaises(AuthorizationError):
                self.herdr.start(execution, {}, "/tmp/p.md", cfg, mock.Mock())

    def test_cancel_outcome_unknown_without_command(self):
        cfg = cfg_runtime("herdr", runtimes={"herdr": {"authorized": True}})
        execution = {"execution_id": "exec-1", "process": {"pane_id": "p1"}}
        outcome = self.herdr.cancel(execution, cfg)
        self.assertEqual(outcome["outcome"], "unknown")

    def test_help_never_runs_bare_herdr(self):
        captured = {}

        def fake_run(argv, **kwargs):
            captured["argv"] = argv
            class P:
                stdout = "usage: herdr ...\n"
                stderr = ""
                returncode = 0
            return P()

        with mock.patch("shutil.which", return_value="/usr/bin/herdr"), \
                mock.patch("subprocess.run", side_effect=fake_run):
            self.herdr.help_text()
        self.assertEqual(captured["argv"], ["/usr/bin/herdr", "--help"])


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
