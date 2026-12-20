"""Integration tests against real installed agent CLIs.

Each test class is gated on the CLI actually being present. When a CLI is
absent the tests are SKIPPED (reported as skipped, never as passing). These
tests exercise real provider integrations, unlike the fixture-based tests in
the other modules.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from helpers import DelegateTestCase, base_plan, components, write_plan  # noqa: E402

from dgate import worktree as WT  # noqa: E402
from dgate.adapters import base as A  # noqa: E402

FREE_MODEL = "opencode/nemotron-3.5-lightning-free"
MARKER = "DELEGATE-REAL-WORKTREE-CHECK"


def load_plan(repo, plan):
    path = write_plan(repo, plan)
    with open(path) as fh:
        return json.load(fh)


def approve_pending(store, orch, run_id):
    for ap in store.list_approvals(run_id):
        if ap.get("decision") is None:
            orch.approve(run_id, ap["approval_id"], "approved", "user")


def _parse_ts(value):
    import datetime
    return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=datetime.timezone.utc)


def _have(name):
    return shutil.which(name) is not None


@unittest.skipUnless(_have("opencode"),
                     "opencode CLI not installed; integration unvalidated")
class TestRealOpenCode(DelegateTestCase):
    def test_discovery_reports_real_version(self):
        registry = A.build_registry()
        descriptors = A.discover_agents()
        by_id = {d["id"]: d for d in descriptors}
        self.assertTrue(by_id["opencode"]["installed"])
        self.assertRegex(by_id["opencode"].get("version") or "", r"\d+\.\d+")
        self.assertGreaterEqual(len(registry["opencode"].known_models()), 1)

    def test_command_construction_matches_real_cli(self):
        adapter = A.get_adapter("opencode")
        execution = {"requested_model": "opencode/nemotron-3.5-lightning-free"}
        argv = adapter.build_command(execution, "/tmp/prompt.md", {})
        self.assertEqual(argv[:2], ["opencode", "run"])
        self.assertIn("--format", argv)
        self.assertEqual(argv[argv.index("-m") + 1],
                         "opencode/nemotron-3.5-lightning-free")
        self.assertTrue(adapter.capabilities()["stdin_prompt"])

    def test_parse_output_real_event_stream(self):
        adapter = A.get_adapter("opencode")
        stdout = (
            '{"type":"text","part":{"type":"text","text":"pong"}}\n'
            '{"type":"step_finish","part":{"reason":"stop","tokens":'
            '{"total":10}}}\n')
        result = adapter.parse_output(stdout, "", 0, {})
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["summary"], "pong")

    def test_in_band_error_with_exit_zero_is_failure(self):
        adapter = A.get_adapter("opencode")
        stdout = json.dumps({
            "type": "error",
            "error": {"name": "UnknownError",
                      "data": {"message": "Unexpected server error."}}})
        result = adapter.parse_output(stdout, "", 0, {})
        self.assertEqual(result["status"], "failed")
        self.assertIn("UnknownError", result["errors"][0])

    def test_end_to_end_real_execution(self):
        cfg, store, orch = components(self.repo)
        plan = base_plan(id="T1", profile="research", mode="single",
                         description="Reply with exactly the word: pong",
                         roles=["researcher"], eligible_agents=["opencode"],
                         isolation="shared")
        cfg["agents"]["allow"] = ["opencode"]
        run = orch.create_run_from_plan("real-opencode", plan)
        orch.execute(run["run_id"], poll_interval=1.0, max_seconds=180)
        executions = store.list_executions(run["run_id"])
        self.assertTrue(executions)
        results = [store.get_result(run["run_id"], e["execution_id"])
                   for e in executions]
        self.assertTrue(all(r is not None for r in results))
        statuses = {r["status"] for r in results}
        self.assertTrue(statuses <= {"completed", "failed"},
                        "unexpected statuses: %s" % statuses)
        if statuses == {"failed"}:
            errors = " | ".join(err for r in results for err in r["errors"])
            self.fail("real opencode execution failed (provider-side): %s"
                      % errors[:500])
        joined = " ".join((r["summary"] or "") for r in results)
        self.assertIn("pong", joined.lower())


@unittest.skipUnless(_have("opencode"),
                     "opencode CLI not installed; integration unvalidated")
class TestRealOpenCodeWorktree(DelegateTestCase):
    """Real repo-modifying opencode execution inside a delegate worktree.

    Proves the worktree lifecycle against a real agent: execution-scoped
    path/branch, isolation from the main tree, diff collection, patch
    integration, and cleanup.
    """

    def _config(self):
        cfg, store, orch = components(self.repo)
        cfg["agents"]["allow"] = ["opencode"]
        cfg.setdefault("agents", {}).setdefault("config", {})["opencode"] = \
            {"auto_approve": True}
        return cfg, store, orch

    def test_single_modifying_real_execution_in_worktree(self):
        cfg, store, orch = self._config()
        plan = base_plan(id="T1", profile="implementation", mode="single",
                         description="Create a file named NOTES.md in the current "
                                     "working directory containing exactly one "
                                     "line: %s. Change nothing else." % MARKER,
                         roles=["implementer"], eligible_agents=["opencode"],
                         isolation="worktree", requested_model=FREE_MODEL)
        run = orch.create_run_from_plan("real-opencode-wt", load_plan(self.repo, plan))
        approve_pending(store, orch, run["run_id"])
        orch.execute(run["run_id"], poll_interval=2.0, max_seconds=300)
        executions = store.list_executions(run["run_id"])
        self.assertEqual(len(executions), 1)
        execution = executions[0]
        self.assertIsNotNone(execution["worktree"])
        wt_path = execution["worktree"]["path"]
        branch = execution["worktree"]["branch"]
        self.assertIn(run["run_id"], wt_path)
        self.assertIn("T1", wt_path)
        self.assertIn(execution["execution_id"], wt_path)
        self.assertIn(execution["execution_id"], branch)
        self.assertTrue(os.path.isdir(wt_path))
        result = store.get_result(run["run_id"], execution["execution_id"])
        self.assertIsNotNone(result)
        self.assertEqual(result["status"], "completed")
        notes = os.path.join(wt_path, "NOTES.md")
        self.assertTrue(os.path.isfile(notes), "real agent did not write NOTES.md")
        with open(notes) as fh:
            self.assertIn(MARKER, fh.read())
        self.assertFalse(os.path.exists(os.path.join(self.repo, "NOTES.md")),
                         "worktree isolation leaked into the main tree")
        out = os.path.join(tempfile.mkdtemp(prefix="dgwt-"), "exec.patch")
        diff = WT.collect_diff(self.repo, wt_path, out)
        self.assertFalse(diff["empty"])
        with open(out) as fh:
            self.assertIn(MARKER, fh.read())
        integration = WT.integrate(self.repo, wt_path, "patch",
                                   require_confirmation=False)
        self.assertEqual(integration["status"], "applied_to_working_tree")
        with open(os.path.join(self.repo, "NOTES.md")) as fh:
            self.assertIn(MARKER, fh.read())
        WT.remove(self.repo, wt_path, force=True)
        self.assertFalse(os.path.exists(wt_path))


@unittest.skipUnless(_have("opencode"),
                     "opencode CLI not installed; integration unvalidated")
class TestRealOpenCodeRedundantWorktree(DelegateTestCase):
    """THE iteration-1 defect surface: redundant executions of ONE repo-
    modifying task under a real agent, real git worktrees, and real
    concurrency. Two real opencode executions run concurrently in two
    execution-scoped worktrees on the same task and modify the same file.

    Honest caveat: both instances are the SAME agent (opencode free model);
    two same-agent instances are not two independent agents, so the
    adjudication-independence caveat from core/conflict-resolution.md applies.
    """

    def test_two_concurrent_real_executions_same_task_same_file(self):
        cfg, store, orch = components(self.repo)
        cfg["agents"]["allow"] = ["opencode"]
        cfg.setdefault("agents", {}).setdefault("config", {})["opencode"] = \
            {"auto_approve": True}
        cfg.setdefault("execution", {})["max_parallel"] = 2
        plan = base_plan(id="T1", profile="implementation", mode="redundant",
                         redundancy_count=2,
                         description="Create a file named NOTES.md in the current "
                                     "working directory containing exactly one "
                                     "line: %s. Change nothing else." % MARKER,
                         roles=["implementer"], eligible_agents=["opencode"],
                         isolation="worktree", requested_model=FREE_MODEL)
        run = orch.create_run_from_plan("real-opencode-redundant",
                                        load_plan(self.repo, plan))
        approve_pending(store, orch, run["run_id"])
        orch.execute(run["run_id"], poll_interval=2.0, max_seconds=600)
        executions = store.list_executions(run["run_id"])
        self.assertEqual(len(executions), 2)
        paths = [e["worktree"]["path"] for e in executions]
        branches = [e["worktree"]["branch"] for e in executions]
        self.assertEqual(len(set(paths)), 2,
                         "execution-scoped worktree paths collided")
        self.assertEqual(len(set(branches)), 2,
                         "execution-scoped branches collided")
        for e in executions:
            self.assertIn(e["execution_id"], e["worktree"]["path"])
            self.assertIn(e["execution_id"], e["worktree"]["branch"])

        # Real concurrency: the two executions' time intervals overlap.
        windows = [(_parse_ts(e["start_time"]), _parse_ts(e["end_time"]))
                   for e in executions]
        overlap = (min(w[1] for w in windows) > max(w[0] for w in windows))
        self.assertTrue(overlap,
                        "executions did not overlap; not real concurrency: %s" % windows)

        results = [store.get_result(run["run_id"], e["execution_id"])
                   for e in executions]
        self.assertTrue(all(r is not None for r in results))
        statuses = {r["status"] for r in results}
        self.assertTrue(statuses <= {"completed", "failed"},
                        "unexpected statuses: %s" % statuses)
        if statuses != {"completed"}:
            errors = " | ".join(err for r in results for err in r["errors"])
            self.fail("real redundant executions did not all complete: %s"
                      % errors[:500])

        # Each worktree contains its own copy of the same-file change; the
        # main tree is untouched (no cross-contamination, no leakage).
        for e in executions:
            notes = os.path.join(e["worktree"]["path"], "NOTES.md")
            self.assertTrue(os.path.isfile(notes))
            with open(notes) as fh:
                self.assertIn(MARKER, fh.read())
        self.assertFalse(os.path.exists(os.path.join(self.repo, "NOTES.md")))

        # Diffs from both worktrees are collectible and non-empty.
        patches = []
        for e in executions:
            out = os.path.join(tempfile.mkdtemp(prefix="dgred-"), "exec.patch")
            diff = WT.collect_diff(self.repo, e["worktree"]["path"], out)
            self.assertFalse(diff["empty"])
            patches.append(out)

        # Adjudication input: the comparison layer must agree with the actual
        # result summaries. Two real LLM runs usually phrase their summaries
        # differently, so disagreement is typically flagged — which is honest
        # (agreement of two same-agent instances would not prove correctness
        # either; see core/conflict-resolution.md). Integration then picks a
        # clean winner without doubling the change.
        from dgate import results as RES
        comparison = RES.compare_results(results)
        summaries = [(r.get("summary") or "") for r in results]
        self.assertEqual(comparison["disagreement"],
                         len(set(summaries)) > 1,
                         "comparison layer disagrees with the result summaries")
        winner = executions[0]
        integration = WT.integrate(self.repo, winner["worktree"]["path"], "patch",
                                   require_confirmation=False)
        self.assertEqual(integration["status"], "applied_to_working_tree")
        with open(os.path.join(self.repo, "NOTES.md")) as fh:
            content = fh.read()
        self.assertIn(MARKER, content)
        self.assertEqual(content.count(MARKER), 1,
                         "integration doubled or mixed the change: %r" % content)
        for e in executions:
            WT.remove(self.repo, e["worktree"]["path"], force=True)
            self.assertFalse(os.path.exists(e["worktree"]["path"]))


@unittest.skipUnless(_have("herdr"),
                     "herdr CLI not installed and no authoritative install "
                     "source exists; integration unvalidated")
class TestRealHerdr(unittest.TestCase):
    def test_help_reference(self):
        proc = subprocess_run(["herdr", "--help"])
        self.assertEqual(proc.returncode, 0)


@unittest.skipUnless(_have("claude"),
                     "claude CLI not installed; integration unvalidated")
class TestRealClaude(unittest.TestCase):
    pass


@unittest.skipUnless(_have("codex"),
                     "codex CLI not installed; integration unvalidated")
class TestRealCodex(unittest.TestCase):
    pass


@unittest.skipUnless(_have("gemini"),
                     "gemini CLI not installed; integration unvalidated")
class TestRealGemini(unittest.TestCase):
    pass


def subprocess_run(argv):
    import subprocess
    return subprocess.run(argv, capture_output=True, text=True, timeout=60)


if __name__ == "__main__":
    unittest.main()
