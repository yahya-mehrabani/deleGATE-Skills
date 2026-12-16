"""Worktree lifecycle tests: creation, isolation, diff, integration, cleanup."""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from helpers import DelegateTestCase, base_plan, write_plan, components  # noqa: E402

from dgate import worktree as WT  # noqa: E402


def load(plan_path):
    with open(plan_path) as fh:
        return json.load(fh)
from dgate.errors import AuthorizationError, ConflictError, ValidationError  # noqa: E402


class TestWorktreeLifecycle(DelegateTestCase):
    def test_create_inspect_diff_remove(self):
        info = WT.create(self.repo, "run-t", "task-a")
        self.assertTrue(os.path.isdir(info["worktree"]))
        self.assertTrue(info["branch"].startswith("delegate/run-t/"))
        # isolation: file created in worktree is invisible in main repo
        with open(os.path.join(info["worktree"], "new.txt"), "w") as fh:
            fh.write("isolated\n")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "new.txt")))
        out = os.path.join(self.repo, "t.patch")
        result = WT.collect_diff(self.repo, info["worktree"], out)
        self.assertFalse(result["empty"])
        with open(out) as fh:
            patch = fh.read()
        self.assertIn("new.txt", patch)
        self.assertIn("isolated", patch)
        removal = WT.remove(self.repo, info["worktree"], force=True)
        self.assertTrue(removal["removed"])
        self.assertFalse(os.path.exists(info["worktree"]))

    def test_existing_user_changes_protected(self):
        with open(os.path.join(self.repo, "user.txt"), "w") as fh:
            fh.write("user edit\n")
        info = WT.create(self.repo, "run-t", "task-a")
        self.assertFalse(os.path.exists(os.path.join(info["worktree"], "user.txt")))
        # Patch integration applies only its own files; user edits survive.
        with open(os.path.join(info["worktree"], "w.txt"), "w") as fh:
            fh.write("agent edit\n")
        result = WT.integrate(self.repo, info["worktree"], "patch", require_confirmation=False)
        self.assertEqual(result["status"], "applied_to_working_tree")
        with open(os.path.join(self.repo, "user.txt")) as fh:
            self.assertEqual(fh.read(), "user edit\n")
        # A patch that WOULD touch the user-modified file is refused.
        with open(os.path.join(info["worktree"], "user.txt"), "w") as fh:
            fh.write("agent overwrite\n")
        result = WT.integrate(self.repo, info["worktree"], "patch", require_confirmation=False)
        self.assertEqual(result["status"], "integration_conflict")
        with open(os.path.join(self.repo, "user.txt")) as fh:
            self.assertEqual(fh.read(), "user edit\n")

    def test_patch_integration_applies_change(self):
        info = WT.create(self.repo, "run-t", "task-a")
        with open(os.path.join(info["worktree"], "feature.txt"), "w") as fh:
            fh.write("feature\n")
        result = WT.integrate(self.repo, info["worktree"], "patch",
                              require_confirmation=False)
        self.assertEqual(result["status"], "applied_to_working_tree")
        with open(os.path.join(self.repo, "feature.txt")) as fh:
            self.assertEqual(fh.read(), "feature\n")

    def test_merge_requires_confirmation_when_policy_demands(self):
        info = WT.create(self.repo, "run-t", "task-a")
        with open(os.path.join(info["worktree"], "f.txt"), "w") as fh:
            fh.write("x\n")
        subprocess.run(["git", "add", "."], cwd=info["worktree"], check=True)
        subprocess.run(["git", "commit", "-qm", "wip"], cwd=info["worktree"], check=True)
        with self.assertRaises(ValidationError):
            WT.integrate(self.repo, info["worktree"], "merge", require_confirmation=True)
        result = WT.integrate(self.repo, info["worktree"], "merge",
                              approval="approved-by-user", require_confirmation=False)
        self.assertEqual(result["status"], "integrated")
        # merge integration makes the main tree dirty-free but modifies files
        self.assertTrue(os.path.exists(os.path.join(self.repo, "f.txt")))

    def test_merge_conflict_is_explicit_failure(self):
        # Diverge: worktree is created FIRST, then main moves the same file.
        info = WT.create(self.repo, "run-t", "task-a")
        with open(os.path.join(self.repo, "shared.txt"), "w") as fh:
            fh.write("main version\n")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "main change"], cwd=self.repo, check=True)
        with open(os.path.join(info["worktree"], "shared.txt"), "w") as fh:
            fh.write("agent version\n")
        subprocess.run(["git", "add", "."], cwd=info["worktree"], check=True)
        subprocess.run(["git", "commit", "-qm", "agent change"], cwd=info["worktree"], check=True)
        result = WT.integrate(self.repo, info["worktree"], "merge",
                              approval="approved", require_confirmation=False)
        self.assertEqual(result["status"], "integration_conflict")
        # main tree left clean (merge aborted)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=self.repo,
                                capture_output=True, text=True).stdout
        self.assertNotIn("UU", status)

    def test_cleanup_refuses_dirty_worktree(self):
        info = WT.create(self.repo, "run-t", "task-a")
        with open(os.path.join(info["worktree"], "wip.txt"), "w") as fh:
            fh.write("unfinished\n")
        with self.assertRaises(ConflictError):
            WT.remove(self.repo, info["worktree"], force=False)
        self.assertTrue(os.path.isdir(info["worktree"]))


class TestWorktreeInExecution(DelegateTestCase):
    def test_modifying_task_gets_worktree(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(description="@@MOCK_WRITE:made.txt create a file")
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        summary = orch.execute(run["run_id"], poll_interval=0.1)
        execution = store.list_executions(run["run_id"])[0]
        self.assertIsNotNone(execution["worktree"])
        self.assertTrue(execution["worktree"]["path"].find("worktrees") >= 0)
        made = os.path.join(execution["worktree"]["path"], "made.txt")
        self.assertTrue(os.path.isfile(made))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "made.txt")))

    def test_shared_isolation_refuses_concurrent_writers(self):
        cfg, store, orch = components(self.repo)
        plan = {"schema_version": "1.0", "request": "r", "risk": "low", "tasks": [
            {"id": "T1", "description": "@@MOCK_HANG_SECONDS=2 one", "profile": "implementation",
             "roles": ["implementer"], "eligible_agents": ["mock"], "mode": "single",
             "isolation": "shared"},
            {"id": "T2", "description": "@@MOCK_HANG_SECONDS=2 two", "profile": "implementation",
             "roles": ["implementer"], "eligible_agents": ["mock"], "mode": "single",
             "isolation": "shared"},
        ]}
        run = orch.create_run_from_plan("test", load(write_plan(self.repo, plan)))
        # T1 takes the shared dir; T2 must be blocked, not co-scheduled.
        orch.begin(run["run_id"])
        orch._schedule_pass(run["run_id"])
        active = orch.active_executions(run["run_id"])
        self.assertEqual(len(active), 1)
        tasks = {t["task_id"]: t for t in store.list_tasks(run["run_id"])}
        self.assertEqual(tasks["T2"]["status"], "blocked")
        self.assertEqual(tasks["T2"]["failure_class"], "shared_directory_conflict")
        orch.cancel_run(run["run_id"])


if __name__ == "__main__":
    unittest.main()
