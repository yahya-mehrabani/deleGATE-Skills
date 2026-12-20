"""Run-report conformance tests (spec 17.2 / task brief 19).

The final `delegate report` output must contain every field SOURCE 2 17.2
requires: original request, execution plan, task graph, agent assignments,
runtime assignments, completed tasks, failed or blocked tasks, verification
results, integration outcomes, conflicts, artifacts, and resource usage.
Integration outcomes and conflicts are sourced from recorded events.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from helpers import (DelegateTestCase, base_plan, run_cli,  # noqa: E402
                     write_config, write_plan)

REPORT_172_FIELDS = (
    "request", "plan", "task_graph", "agent_assignments",
    "runtime_assignments", "completed_tasks", "failed_or_blocked_tasks",
    "results", "verification", "integration_outcomes", "conflicts",
    "artifacts", "resource_usage",
)


class TestRunReport(DelegateTestCase):

    def _run_single_worktree_task(self):
        write_config(self.repo)
        plan = base_plan(
            description="write file NOTES.md per the task @@MOCK_WRITE:NOTES.md",
        )
        plan_path = write_plan(self.repo, plan)
        request_path = os.path.join(self.repo, "request.txt")
        with open(request_path, "w") as fh:
            fh.write("test request")
        _code, created, _err = run_cli(self.repo, "create-run",
                                       "--plan-file", plan_path,
                                       "--request-file", request_path)
        run_id = created["run_id"]
        run_cli(self.repo, "execute", "--run-id", run_id)
        return run_id

    def _execution_worktree(self, run_id):
        _code, report, _err = run_cli(self.repo, "report", "--run-id", run_id)
        wt = report["agent_assignments"][0]["worktree"]
        self.assertTrue(wt and wt.get("path"))
        return wt["path"]

    def test01_report_contains_every_spec_172_field(self):
        run_id = self._run_single_worktree_task()
        _code, report, _err = run_cli(self.repo, "report", "--run-id", run_id)
        for field in REPORT_172_FIELDS:
            self.assertIn(field, report, "missing Run-report field: %s" % field)
        self.assertEqual(report["request"], "test request")
        self.assertIn("T1", report["completed_tasks"])
        self.assertEqual(report["status"], "completed")
        self.assertTrue(report["agent_assignments"])
        self.assertTrue(report["runtime_assignments"])
        self.assertEqual(report["runtime_assignments"][0]["runtime_id"],
                         "headless")
        self.assertTrue(report["resource_usage"]["executions_total"] >= 1)
        self.assertGreaterEqual(report["resource_usage"]["events_total"], 1)

    def test02b_verification_records_reported(self):
        run_id = self._run_single_worktree_task()
        _code, report, _err = run_cli(self.repo, "report", "--run-id", run_id)
        self.assertEqual(report["verification"], [])
        exec_id = report["agent_assignments"][0]["execution_id"]
        run_cli(self.repo, "verify-result", "--run-id", run_id,
                "--execution-id", exec_id, "--verdict", "passed",
                "--reviewer", "independent_tester", "--notes", "checked")
        _code, report, _err = run_cli(self.repo, "report", "--run-id", run_id)
        self.assertEqual(len(report["verification"]), 1)
        self.assertEqual(report["verification"][0]["verdict"], "passed")
        self.assertEqual(report["verification"][0]["reviewer"],
                         "independent_tester")

    def test02_integration_outcomes_recorded_and_reported(self):
        run_id = self._run_single_worktree_task()
        wt_path = self._execution_worktree(run_id)
        _code, result, _err = run_cli(
            self.repo, "worktree", "integrate", "--run-id", run_id,
            "--task-id", "T1", "--worktree", wt_path, "--strategy", "patch")
        self.assertEqual(result["status"], "applied_to_working_tree")
        _code, report, _err = run_cli(self.repo, "report", "--run-id", run_id)
        self.assertEqual(len(report["integration_outcomes"]), 1)
        outcome = report["integration_outcomes"][0]
        self.assertEqual(outcome["task_id"], "T1")
        self.assertEqual(outcome["strategy"], "patch")
        self.assertEqual(outcome["status"], "applied_to_working_tree")

    def test03_integration_conflict_recorded_as_conflict(self):
        run_id = self._run_single_worktree_task()
        wt_path = self._execution_worktree(run_id)
        with open(os.path.join(self.repo, "NOTES.md"), "w") as fh:
            fh.write("user has uncommitted local changes\n")
        _code, result, _err = run_cli(
            self.repo, "worktree", "integrate", "--run-id", run_id,
            "--task-id", "T1", "--worktree", wt_path, "--strategy", "patch")
        self.assertEqual(result["status"], "integration_conflict")
        _code, report, _err = run_cli(self.repo, "report", "--run-id", run_id)
        self.assertEqual(len(report["conflicts"]), 1)
        conflict = report["conflicts"][0]
        self.assertEqual(conflict["kind"], "integration_conflict")
        self.assertEqual(conflict["task_id"], "T1")

    def test04_failed_tasks_listed_in_failed_or_blocked(self):
        write_config(self.repo)
        plan = base_plan(
            description="failing task @@MOCK_FAIL",
        )
        plan_path = write_plan(self.repo, plan)
        request_path = os.path.join(self.repo, "request.txt")
        with open(request_path, "w") as fh:
            fh.write("test request")
        _code, created, _err = run_cli(self.repo, "create-run",
                                       "--plan-file", plan_path,
                                       "--request-file", request_path)
        run_id = created["run_id"]
        run_cli(self.repo, "execute", "--run-id", run_id)
        _code, report, _err = run_cli(self.repo, "report", "--run-id", run_id)
        self.assertEqual(report["completed_tasks"], [])
        failed = report["failed_or_blocked_tasks"]
        self.assertTrue(failed)
        self.assertEqual(failed[0]["task_id"], "T1")
        self.assertEqual(failed[0]["status"], "failed")
        self.assertTrue(report["resource_usage"]["executions_failed"] >= 1)


if __name__ == "__main__":
    unittest.main()
