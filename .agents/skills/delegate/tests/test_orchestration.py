"""Orchestration tests: dependencies, parallelism, concurrency limits,
redundancy, approvals, recovery."""

import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from helpers import DelegateTestCase, base_plan, write_plan, components  # noqa: E402

from dgate.errors import AuthorizationError, ConflictError  # noqa: E402


def load(plan_path):
    with open(plan_path) as fh:
        return json.load(fh)


class TestDependencyOrdering(DelegateTestCase):
    def test_dependent_task_waits(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(id="T1", description="first @@MOCK_WRITE:first.txt")
        plan["tasks"].append({
            "id": "T2", "description": "second", "profile": "research",
            "roles": ["researcher"], "eligible_agents": ["mock"],
            "dependencies": ["T1"], "mode": "single", "isolation": "shared",
        })
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        tasks = {t["task_id"]: t for t in summary["tasks"]}
        self.assertEqual(tasks["T1"]["status"], "completed")
        self.assertEqual(tasks["T2"]["status"], "completed")
        events = store.read_events(run["run_id"])
        t1_done = next(e["timestamp"] for e in events
                       if e["event_type"] == "status_changed"
                       and e.get("task_id") == "T1"
                       and e["payload"].get("to") == "completed")
        t2_start = next(e["timestamp"] for e in events
                        if e["event_type"] == "status_changed"
                        and e.get("task_id") == "T2"
                        and e["payload"].get("to") == "running")
        self.assertLessEqual(t1_done, t2_start)

    def test_dependency_failure_blocks_dependent(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(id="T1", description="@@MOCK_FAIL fail on purpose",
                         profile="research")
        plan["tasks"].append({
            "id": "T2", "description": "dependent", "profile": "research",
            "roles": ["researcher"], "eligible_agents": ["mock"],
            "dependencies": ["T1"], "mode": "single", "isolation": "shared",
        })
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        tasks = {t["task_id"]: t for t in summary["tasks"]}
        self.assertEqual(tasks["T1"]["status"], "failed")
        self.assertEqual(tasks["T2"]["status"], "pending")

    def test_verification_failure_blocks_dependents(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(id="T1", description="ok task")
        plan["tasks"].append({
            "id": "T2", "description": "dependent", "profile": "research",
            "roles": ["researcher"], "eligible_agents": ["mock"],
            "dependencies": ["T1"], "mode": "single", "isolation": "shared",
        })
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        execution = store.list_executions(run["run_id"])[0]
        from dgate import results as RES
        RES.record_verification(store, run["run_id"], execution["execution_id"],
                                verdict="failed", reviewer="independent_tester",
                                notes="tests did not pass")
        ready = orch.ready_tasks(run["run_id"])
        self.assertEqual([t["task_id"] for t in ready], [])


class TestParallelAndLimits(DelegateTestCase):
    def test_parallel_tasks_respect_max_parallel(self):
        cfg, store, orch = components(self.repo)
        plan = {"schema_version": "1.0", "request": "r", "risk": "low", "tasks": []}
        for i in range(3):
            plan["tasks"].append({
                "id": "T%d" % (i + 1),
                "description": "@@MOCK_HANG_SECONDS=1 task %d" % i,
                "profile": "research", "roles": ["researcher"],
                "eligible_agents": ["mock"], "mode": "single", "isolation": "shared",
            })
        cfg["execution"]["max_parallel"] = 2
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        # observe in-flight count during execution
        max_seen = [0]

        original_schedule = orch._schedule_pass

        def spy(run_id):
            scheduled = original_schedule(run_id)
            active = orch.active_executions(run_id)
            max_seen[0] = max(max_seen[0], len(active))
            return scheduled

        orch._schedule_pass = spy
        orch.execute(run["run_id"], poll_interval=0.1)
        self.assertLessEqual(max_seen[0], 2)
        self.assertEqual(len(summary_tasks := store.list_tasks(run["run_id"])), 3)
        self.assertTrue(all(t["status"] == "completed" for t in summary_tasks))

    def test_per_agent_concurrency_limit(self):
        cfg, store, orch = components(self.repo)
        cfg["agents"]["max_concurrency"] = {"mock": 1}
        plan = {"schema_version": "1.0", "request": "r", "risk": "low", "tasks": []}
        for i in range(2):
            plan["tasks"].append({
                "id": "T%d" % (i + 1),
                "description": "@@MOCK_HANG_SECONDS=1 task %d" % i,
                "profile": "research", "roles": ["researcher"],
                "eligible_agents": ["mock"], "mode": "single", "isolation": "shared",
            })
        cfg["execution"]["max_parallel"] = 4
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        max_same_agent = [0]
        original = orch._schedule_pass

        def spy(run_id):
            scheduled = original(run_id)
            counts = orch.agent_in_flight(run_id)
            max_same_agent[0] = max(max_same_agent[0], counts.get("mock", 0))
            return scheduled

        orch._schedule_pass = spy
        orch.execute(run["run_id"], poll_interval=0.1)
        self.assertLessEqual(max_same_agent[0], 1)


class TestRedundantExecution(DelegateTestCase):
    def test_redundant_creates_independent_executions(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(id="T1", profile="research", mode="redundant",
                         redundancy_count=3,
                         description="research question", roles=["researcher"])
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        # Redundant fan-out requires explicit plan approval under the auto policy.
        self.assertTrue(run["plan_approval"]["required"])
        approval_id = store.list_approvals(run["run_id"])[0]["approval_id"]
        orch.approve(run["run_id"], approval_id, "approved", "user")
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        executions = store.list_executions(run["run_id"])
        self.assertEqual(len(executions), 3)
        self.assertEqual(len({e["execution_id"] for e in executions}), 3)
        self.assertEqual(len({e["agent_id"] for e in executions}), 1)  # only mock available
        for e in executions:
            self.assertEqual(e["redundancy_group"], "rg-T1")
        results = [store.get_result(run["run_id"], e["execution_id"])
                   for e in executions]
        self.assertTrue(all(r["status"] == "completed" for r in results))

    def test_redundant_with_worktree_isolation(self):
        # Regression (iteration-1 blocking defect): redundant executions of ONE
        # repo-modifying task used to collide on a task-scoped worktree path
        # and branch. Worktree paths/branches are now execution-scoped.
        cfg, store, orch = components(self.repo)
        plan = base_plan(id="T1", profile="implementation", mode="redundant",
                         redundancy_count=2,
                         description="@@MOCK_WRITE:notes.txt append a line",
                         roles=["implementer"])
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        approval_id = store.list_approvals(run["run_id"])[0]["approval_id"]
        orch.approve(run["run_id"], approval_id, "approved", "user")
        orch.execute(run["run_id"], poll_interval=0.1)
        executions = store.list_executions(run["run_id"])
        self.assertEqual(len(executions), 2)
        paths = [e["worktree"]["path"] for e in executions]
        branches = [e["worktree"]["branch"] for e in executions]
        self.assertEqual(len(set(paths)), 2, "worktree paths must be distinct")
        self.assertEqual(len(set(branches)), 2, "worktree branches must be distinct")
        for e in executions:
            self.assertIn(e["execution_id"], e["worktree"]["path"])
            self.assertIn(e["execution_id"], e["worktree"]["branch"])
            self.assertTrue(os.path.isdir(e["worktree"]["path"]))
            self.assertTrue(os.path.isfile(
                os.path.join(e["worktree"]["path"], "notes.txt")))
        # Neither execution may have written into the main working tree.
        self.assertFalse(os.path.exists(os.path.join(self.repo, "notes.txt")))

    def test_disagreement_flags_adjudication(self):
        # Both mock agents return the same deterministic summary, so instead we
        # simulate disagreement at the results layer.
        from dgate import results as RES
        comparison = RES.compare_results([
            {"status": "completed", "summary": "answer A"},
            {"status": "completed", "summary": "answer B"},
        ])
        self.assertTrue(comparison["disagreement"])
        self.assertIn("not proof of correctness", comparison["note"])


class TestApprovals(DelegateTestCase):
    def test_high_risk_requires_plan_approval(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan()
        plan["risk"] = "high"
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        self.assertTrue(run["plan_approval"]["required"])
        with self.assertRaises(AuthorizationError):
            orch.execute(run["run_id"], wait=False)
        approval_id = store.list_approvals(run["run_id"])[0]["approval_id"]
        orch.approve(run["run_id"], approval_id, "approved", "user")
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        self.assertEqual(summary["status"], "completed")

    def test_approval_is_operation_specific(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan()
        plan["risk"] = "high"
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        approval_id = store.list_approvals(run["run_id"])[0]["approval_id"]
        # Approve a different operation: plan_execution remains unapproved.
        other = __import__("dgate.state", fromlist=["make_approval"]).make_approval(
            run["run_id"], "unrelated_operation")
        store.save_approval(run["run_id"], other)
        store.update_manifest(run["run_id"], lambda m: m.update({"status": "planned"}))
        with self.assertRaises(AuthorizationError):
            orch.begin(run["run_id"])
        orch.approve(run["run_id"], approval_id, "approved", "user")
        self.assertIsNotNone(store.has_approved(run["run_id"], "plan_execution"))
        self.assertIsNone(store.has_approved(run["run_id"], "different_op"))

    def test_policy_always_requires_approval(self):
        cfg, store, orch = components(self.repo)
        cfg["delegation"]["require_plan_approval"] = "always"
        plan = base_plan()
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        self.assertTrue(run["plan_approval"]["required"])


class TestPlanValidation(unittest.TestCase):
    def test_invalid_plan_rejected(self):
        from dgate.orchestrator import validate_plan
        errors = validate_plan({"tasks": []})
        self.assertTrue(any("non-empty" in e for e in errors))
        errors = validate_plan({"tasks": [{"id": "T1"}, {"id": "T1"}]})
        self.assertTrue(any("duplicate" in e for e in errors))
        errors = validate_plan({"tasks": [{"id": "T2", "description": "x",
                                           "dependencies": ["T1"]}]})
        self.assertTrue(any("unknown" in e for e in errors))
        errors = validate_plan({"tasks": [{"id": "T1", "description": "x",
                                           "mode": "swarm"}]})
        self.assertTrue(any("invalid mode" in e for e in errors))


class TestNestedDelegation(DelegateTestCase):
    def test_nested_disabled_by_default(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan()
        old = os.environ.pop("DELEGATE_NESTING_DEPTH", None)
        try:
            os.environ["DELEGATE_NESTING_DEPTH"] = "1"
            with self.assertRaises(AuthorizationError):
                orch.create_run_from_plan("inner", plan)
        finally:
            if old is not None:
                os.environ["DELEGATE_NESTING_DEPTH"] = old
            else:
                os.environ.pop("DELEGATE_NESTING_DEPTH", None)

    def test_nested_with_depth_limit(self):
        cfg, store, orch = components(self.repo)
        cfg["delegation"]["nested"] = {"enabled": True, "max_depth": 2}
        plan = base_plan()
        old = os.environ.pop("DELEGATE_NESTING_DEPTH", None)
        try:
            os.environ["DELEGATE_NESTING_DEPTH"] = "2"
            with self.assertRaises(AuthorizationError):
                orch.create_run_from_plan("too deep", plan)
            os.environ["DELEGATE_NESTING_DEPTH"] = "1"
            run = orch.create_run_from_plan("ok depth", plan)
            self.assertEqual(run["delegation_depth"], 1)
        finally:
            if old is not None:
                os.environ["DELEGATE_NESTING_DEPTH"] = old
            else:
                os.environ.pop("DELEGATE_NESTING_DEPTH", None)


class TestRecovery(DelegateTestCase):
    def test_inspect_does_not_modify(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(description="@@MOCK_HANG_SECONDS=5 slow")
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        orch.begin(run["run_id"])
        orch.execute(run["run_id"], wait=False)
        from dgate.recovery import RecoveryManager
        rm = RecoveryManager(orch)
        assessment = rm.reconcile(run["run_id"])
        self.assertEqual(assessment["executions"][0]["classification"], "continue")
        after = store.list_executions(run["run_id"])[0]["status"]
        self.assertEqual(after, "submitted")
        orch.cancel_run(run["run_id"])

    def test_resume_finalizes_exited_execution(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(description="quick task")
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        orch.begin(run["run_id"])
        orch.execute(run["run_id"], wait=False)
        # Simulate orchestrator death: execution stays 'submitted' though the
        # process already exited.
        execution = store.list_executions(run["run_id"])[0]
        self.assertEqual(execution["status"], "submitted")
        # Simulate orchestrator death after the agent process already exited:
        # wait until the recorded process is gone before reconciling.
        from dgate import procman
        deadline = time.time() + 10
        while time.time() < deadline:
            if procman.process_identity(execution["process"]["pid"]) is None:
                break
            time.sleep(0.1)
        from dgate.recovery import RecoveryManager
        rm = RecoveryManager(orch)
        result = rm.resume(run["run_id"])
        actions = {a["action"] for a in result["actions"]}
        self.assertIn("finalized", actions)
        self.assertEqual(store.list_executions(run["run_id"])[0]["status"], "completed")

    def test_ambiguous_not_automatically_retried(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan()
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        orch.begin(run["run_id"])
        orch.execute(run["run_id"], wait=False)
        execution = store.list_executions(run["run_id"])[0]
        # Corrupt the process record to simulate unknown runtime state.
        store.update_execution(run["run_id"], execution["execution_id"],
                               lambda e: e.update({"process": {}}))
        from dgate.recovery import RecoveryManager
        rm = RecoveryManager(orch)
        assessment = rm.reconcile(run["run_id"])
        self.assertEqual(assessment["executions"][0]["classification"], "ambiguous")
        self.assertIn("must be resolved manually", assessment["recommendation"])
        result = rm.resume(run["run_id"])
        self.assertTrue(any("left_ambiguous" in a["action"] for a in result["actions"]))
        # A restart attempt while ambiguous is refused.
        with self.assertRaises(ConflictError):
            rm.restart_task(run["run_id"], execution["task_id"])
        orch.cancel_run(run["run_id"])

    def test_abandon_preserves_artifacts(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan()
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        orch.begin(run["run_id"])
        orch.execute(run["run_id"], wait=False)
        from dgate.recovery import RecoveryManager
        rm = RecoveryManager(orch)
        rm.abandon(run["run_id"], reason="testing abandon")
        manifest = store.get_manifest(run["run_id"])
        self.assertEqual(manifest["status"], "abandoned")
        run_dir = store.run_dir(run["run_id"])
        self.assertTrue(os.path.isdir(os.path.join(run_dir, "artifacts")))
        self.assertTrue(os.path.isdir(os.path.join(run_dir, "executions")))
        orch.cancel_run(run["run_id"])


class TestCancellationOutcomes(DelegateTestCase):
    """Cancellation outcomes stay inside the canonical five-state vocabulary
    (spec 16.2) and distinguish requested / accepted / terminated."""

    def test_cancel_live_execution_canonical_outcome(self):
        from dgate import vocabulary as V
        cfg, store, orch = components(self.repo)
        plan = base_plan(description="@@MOCK_HANG_SECONDS=5 slow")
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        orch.begin(run["run_id"])
        orch.execute(run["run_id"], wait=False)
        execution = store.list_executions(run["run_id"])[0]
        outcome = orch.cancel_execution(run["run_id"], execution["execution_id"],
                                        reason="test cancel")
        self.assertIn(outcome["outcome"], V.CANCELLATION_OUTCOMES)
        self.assertTrue(outcome["requested"])
        self.assertTrue(outcome["accepted"])
        self.assertEqual(outcome["outcome"], "terminated")
        event_types = {e["event_type"] for e in store.read_events(run["run_id"])}
        self.assertIn("cancellation_requested", event_types)
        self.assertIn("cancellation_accepted", event_types)
        self.assertEqual(store.get_execution(run["run_id"],
                                             execution["execution_id"])["status"],
                         "cancelled")

    def test_interrupted_run_resume_marks_orphan_failed(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(description="@@MOCK_HANG_SECONDS=30 never finishes")
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        orch.begin(run["run_id"])
        orch.execute(run["run_id"], wait=False)
        execution = store.list_executions(run["run_id"])[0]
        pid = execution["process"]["pid"]
        os.kill(pid, 9)
        for _ in range(50):
            import dgate.procman as procman
            if procman.process_identity(pid) is None:
                break
            time.sleep(0.1)
        from dgate.recovery import RecoveryManager
        rm = RecoveryManager(orch)
        assessment = rm.reconcile(run["run_id"])
        self.assertIn(assessment["executions"][0]["classification"],
                      ("finalizable", "orphaned", "lost"))
        result = rm.resume(run["run_id"])
        actions = {a["action"] for a in result["actions"]}
        self.assertTrue(actions & {"finalized", "marked_failed"}, actions)
        final_status = store.get_execution(run["run_id"],
                                           execution["execution_id"])["status"]
        self.assertIn(final_status, ("failed", "completed"))
        store.update_task(run["run_id"], "T1",
                          lambda t: t.update({"status": "failed"}), force=True)
        orch.cancel_run(run["run_id"])


if __name__ == "__main__":
    unittest.main()
