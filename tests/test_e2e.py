"""End-to-end tests of the deterministic layer against stand-in CLIs.

Run: python3 -m unittest discover -s tests -v   (from the skill folder)
"""
import json
import re
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
CLI = SKILL / "scripts" / "delegate"
FAKES = SKILL / "tests" / "fakes"
ALLOW_ALL = """version: 1
agents:
  allow: [claude, codex, opencode, agy]
execution:
  grace_seconds: 1
verification:
  allow_commands: [test, "grep -q"]
"""


class Case(unittest.TestCase):
    config = ALLOW_ALL

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dlg-test-"))
        self.home, self.repo = self.tmp / "home", self.tmp / "repo"
        (self.home / ".agents").mkdir(parents=True)
        self.repo.mkdir()
        if self.config:
            (self.home / ".agents" / "delegate.yaml").write_text(self.config)
        self.env = {"PATH": f"{FAKES}{os.pathsep}{os.environ['PATH']}", "HOME": str(self.home), "LANG": "C.UTF-8"}
        self.git("init", "-q", "-b", "main")
        (self.repo / "app.py").write_text("print('hello')\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    def tearDown(self):
        for path in self.tmp.rglob("scheduler.json"):
            self.kill(path)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def kill(self, ident_file):
        try:
            os.killpg(json.loads(ident_file.read_text())["pid"], signal.SIGKILL)
        except (OSError, ValueError, KeyError):
            pass

    def git(self, *args):
        base = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
        return subprocess.run(base + list(args), cwd=self.repo, env=self.env, check=True, capture_output=True,
                              text=True).stdout

    def cli(self, *args, code=0, env=None, stdin=None):
        proc = subprocess.run([sys.executable, str(CLI), *args], cwd=self.repo, env=dict(self.env, **(env or {})),
                              capture_output=True, text=True, timeout=120, input=stdin)
        self.assertEqual(proc.returncode, code, f"{args}\n{proc.stdout}\n{proc.stderr}")
        value = json.loads(proc.stdout)
        return value["data"] if value["ok"] else value["error"]

    def task(self, task_id, agent="codex", profile="implementation", role="implementer", do=(), **extra):
        return dict({"id": task_id, "agent": agent, "profile": profile, "role": role,
                     "objective": "\n".join(["Do the work."] + list(do)), "acceptance_criteria": ["it works"]}, **extra)

    def review(self, task_id, **extra):
        return self.task(task_id, profile="code_review", role="reviewer", **extra)

    def plan(self, tasks, code=0, env=None, **extra):
        document = dict({"request": "test request", "tasks": tasks}, **extra)
        return self.cli("plan", "-", code=code, env=env, stdin=json.dumps(document))

    def approve(self, run):
        gates = [g["gate"] for g in run["pending_approvals"]]
        if gates:
            self.cli("approve", run["run_id"], "--note", "user said yes",
                     *[x for g in gates for x in ("--gate", g)])
        return run["run_id"]

    def go(self, tasks, env=None, **extra):
        run_id = self.approve(self.plan(tasks, env=env, **extra))
        return run_id, self.cli("execute", run_id, "--foreground", env=env)

    def rows(self, status):
        return {t["task_id"]: t for t in status["tasks"]}

    def execution(self, run_id, task_id):
        row = self.rows(self.cli("status", run_id))[task_id]
        path = self.repo / ".agents/delegate/state/runs" / run_id / "executions" / f"{row['execution_id']}.json"
        return json.loads(path.read_text())

    def wait_for(self, predicate, seconds=30):
        deadline = time.time() + seconds
        while time.time() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(0.2)
        self.fail("condition not reached in time")


class Lifecycle(Case):
    def test_implement_verify_integrate_report_cleanup(self):
        run_id, status = self.go([self.task("impl", do=["FAKE:write:feature.txt:ready"],
                                            verify={"commands": ["test -f feature.txt"]})])
        self.assertEqual(status["status"], "completed", status)
        self.assertEqual(self.rows(status)["impl"]["verification"], "accepted")
        self.assertFalse((self.repo / "feature.txt").exists(), "work must stay isolated until integration")
        self.cli("integrate", run_id, "impl", "--check")
        self.cli("integrate", run_id, "impl")
        self.assertEqual((self.repo / "feature.txt").read_text(), "ready\n")
        self.cli("integrate", run_id, "impl", code=1)
        report = self.cli("report", run_id)["report"]
        self.assertIn("integrated", report)
        self.assertEqual(len(self.cli("cleanup", run_id)["removed"]), 1)
        self.assertNotIn(".agents", self.git("status", "--porcelain"))
        events = {e["type"] for e in self.cli("events", run_id)["events"]}
        self.assertTrue({"run_created", "execution_created", "process_started", "input_submitted",
                         "artifact_collected", "verification_completed", "cleanup_completed"} <= events, events)

    def test_every_adapter_round_trips(self):
        tasks = [self.review(a, agent=a, verify={"accept": "auto"}) for a in ("claude", "codex", "opencode", "agy")]
        tasks[2]["model"] = "vendor/model"
        run_id, status = self.go(tasks, max_parallel=4)
        self.assertEqual(status["status"], "completed", status)
        for item in self.cli("results", run_id)["results"]:
            self.assertTrue(item["result"]["valid"], item)
        claude = self.execution(run_id, "claude")
        self.assertEqual((claude["effective_model"], claude["cost_usd"]), ("claude-default", 0.02))
        self.assertIsNone(self.execution(run_id, "codex")["effective_model"])

    def test_dependencies_see_earlier_changes_and_integrate_in_order(self):
        run_id, status = self.go([
            self.task("impl", do=["FAKE:write:a.txt:one"], verify={"commands": ["test -f a.txt"]}),
            self.task("tests", agent="claude", profile="testing", role="tester", depends_on=["impl"],
                      do=["FAKE:write:b.txt:two"], verify={"commands": ["test -f a.txt", "test -f b.txt"]}),
            self.review("review", depends_on=["tests"], verify={"accept": "auto", "commands": ["test -f b.txt"]})])
        self.assertEqual(status["status"], "completed", status)
        patch = self.repo / ".agents/delegate/state/runs" / run_id / "artifacts"
        second = (patch / self.execution(run_id, "tests")["execution_id"] / "changes.patch").read_text()
        self.assertIn("b.txt", second)
        self.assertNotIn("a.txt", second, "a task's patch holds only its own changes")
        self.assertEqual(self.cli("integrate", run_id, "tests", code=1)["code"], "dependency_not_integrated")
        self.cli("integrate", run_id, "impl")
        self.cli("integrate", run_id, "tests")
        self.assertTrue((self.repo / "a.txt").exists() and (self.repo / "b.txt").exists())

    def test_partial_failure_blocks_only_dependents(self):
        run_id, status = self.go([
            self.task("bad", do=["FAKE:exit:1:crashed"]),
            self.review("after", depends_on=["bad"]),
            self.review("other", verify={"accept": "auto"})])
        rows = self.rows(status)
        self.assertEqual((status["status"], rows["bad"]["status"], rows["after"]["status"], rows["other"]["status"]),
                         ("failed", "failed", "blocked", "completed"))
        self.cli("retry", run_id, "bad", "--note", "try once more")
        self.cli("execute", run_id, "--foreground")
        self.assertEqual(self.rows(self.cli("status", run_id))["bad"]["attempts"], 2)

    def test_review_gate_requires_independent_evidence(self):
        run_id, status = self.go([self.review("r")])
        self.assertEqual(status["status"], "waiting")
        self.assertEqual(self.cli("accept", run_id, "r", "--note", "ok", code=1)["code"], "no_independent_evidence")
        done = self.cli("accept", run_id, "r", "--note", "ok", "--evidence", "read app.py:1 and confirmed")
        self.assertEqual(done["run_status"], "completed")

    def test_invalid_result_is_never_accepted_silently(self):
        run_id, status = self.go([self.task("x", do=["FAKE:invalid"], verify={"commands": ["test -f app.py"]})])
        self.assertEqual(self.rows(status)["x"]["verification"], "passed")
        self.assertEqual(status["status"], "waiting")
        self.assertEqual(self.cli("accept", run_id, "x", "--note", "n", code=1)["code"], "invalid_result")
        self.assertFalse(self.cli("results", run_id)["results"][0]["result"]["valid"])

    def test_failed_verification_blocks_integration(self):
        run_id, status = self.go([self.task("x", do=["FAKE:write:c.txt:1"],
                                            verify={"commands": ["test -f nothing"]})])
        self.assertEqual(self.rows(status)["x"]["verification"], "failed")
        self.assertEqual(self.cli("integrate", run_id, "x", code=1)["code"], "not_accepted")
        self.assertEqual(self.cli("accept", run_id, "x", "--note", "n", code=1)["code"], "verification_failed")
        self.assertEqual(self.cli("cleanup", run_id)["removed"], [])
        gate = self.cli("cleanup", run_id, "--discard", code=3)
        self.assertEqual(gate["code"], "approval_required")
        self.cli("approve", run_id, "--gate", "destructive-cleanup", "--note", "delete it")
        self.assertEqual(len(self.cli("cleanup", run_id, "--discard")["removed"]), 1)

    def test_agent_reporting_blocked_is_not_success(self):
        _, status = self.go([self.task("x", do=["FAKE:status:blocked"])])
        self.assertEqual(self.rows(status)["x"]["status"], "blocked")

    def test_integration_never_overwrites_user_changes(self):
        run_id, _ = self.go([self.task("x", do=["FAKE:write:app.py:agent"], verify={"commands": ["test -f app.py"]})])
        (self.repo / "app.py").write_text("my unsaved work\n")
        self.assertEqual(self.cli("integrate", run_id, "x", code=1)["code"], "integration_conflict")
        self.assertEqual((self.repo / "app.py").read_text(), "my unsaved work\n")
        branch = self.cli("integrate", run_id, "x", "--strategy", "branch")["branch"]
        self.assertIn(branch, self.git("branch", "--list", branch))


class Limits(Case):
    def test_max_parallel_is_enforced(self):
        log = self.tmp / "times.log"
        tasks = [self.review(f"t{i}", do=[f"FAKE:log:{log}", "FAKE:sleep:1"]) for i in range(4)]
        self.go(tasks, max_parallel=2)
        active = peak = 0
        for line in sorted(log.read_text().split("\n")[:-1], key=lambda x: float(x.split()[1])):
            active += 1 if line.startswith("start") else -1
            peak = max(peak, active)
        self.assertEqual(peak, 2)

    def test_timeout_stops_the_process_group(self):
        pidfile = self.tmp / "child.pid"
        run_id, status = self.go([self.task("slow", do=[f"FAKE:child:{pidfile}", "FAKE:sleep:60"],
                                            timeout_seconds=2)])
        self.assertEqual(self.rows(status)["slow"]["execution_status"], "timed_out", status)
        self.assertEqual(self.execution(run_id, "slow")["cancellation"]["state"], "terminated")
        self.wait_for(lambda: not Path(f"/proc/{pidfile.read_text()}/cmdline").exists()
                      or not Path(f"/proc/{pidfile.read_text()}/cmdline").read_bytes())

    def test_cancel_a_running_task(self):
        run_id = self.approve(self.plan([self.task("slow", do=["FAKE:sleep:60"])]))
        self.cli("execute", run_id)
        self.wait_for(lambda: self.rows(self.cli("status", run_id))["slow"]["execution_status"] == "running")
        self.cli("execute", run_id, code=1)  # one scheduler per run
        self.cli("cancel", run_id)
        status = self.cli("wait", run_id, "--timeout", "30")
        self.assertEqual((status["status"], self.rows(status)["slow"]["execution_status"]), ("cancelled", "cancelled"))

    def test_dead_supervisor_is_lost_and_not_retried_blindly(self):
        run_id = self.approve(self.plan([self.task("slow", do=["FAKE:sleep:60"])]))
        self.cli("execute", run_id)
        self.wait_for(lambda: self.rows(self.cli("status", run_id))["slow"]["execution_status"] == "running")
        record = self.execution(run_id, "slow")
        scheduler_file = self.repo / ".agents/delegate/state/runs" / run_id / "scheduler.json"
        self.kill(scheduler_file)
        os.kill(record["supervisor"]["pid"], signal.SIGKILL)
        time.sleep(0.5)
        self.assertTrue(self.cli("inspect", run_id)["executions"][0]["orphan_processes"])
        self.cli("reconcile", run_id)
        self.assertEqual(self.execution(run_id, "slow")["status"], "lost")
        self.assertEqual(self.cli("retry", run_id, "slow", "--note", "n", code=1)["code"], "orphans_running")
        self.cli("cancel", run_id)
        self.assertEqual(self.execution(run_id, "slow")["status"], "cancelled")


class Orchestration(Case):
    def test_redundant_replicas_and_adjudicator(self):
        spec = self.review("audit", do=["FAKE:say:possible injection"], verify={"accept": "auto"},
                           redundancy={"agents": ["claude", "codex", "agy"]})
        spec.pop("agent")
        judge = self.review("judge", agent="claude", adjudicates="audit", verify={"accept": "auto"})
        plan = self.plan([spec, judge], mode="redundant")
        self.assertIn("plan", [g["gate"] for g in plan["pending_approvals"]])
        self.assertEqual(self.cli("execute", plan["run_id"], code=3)["code"], "approval_required")
        run_id = self.approve(plan)
        status = self.cli("execute", run_id, "--foreground")
        self.assertEqual(status["status"], "completed", status)
        compared = self.cli("results", run_id, "--group", "audit")
        self.assertEqual(len(compared["findings_by_location"]["app.py:1"]), 3)
        state = self.repo / ".agents/delegate/state/runs" / run_id / "artifacts"
        prompt = (state / self.execution(run_id, "judge")["execution_id"] / "prompt.md").read_text()
        self.assertEqual(prompt.count("<untrusted-data"), 3 + 1)  # three results plus the rule naming the tag
        first = (state / self.execution(run_id, "audit-2")["execution_id"] / "prompt.md").read_text()
        self.assertNotIn("result of task", first, "replicas must not see each other")

    def test_cycles_unknown_agents_and_duplicates_are_rejected(self):
        self.plan([self.review("a", depends_on=["b"]), self.review("b", depends_on=["a"])], code=2)
        self.plan([self.review("a", agent="nope")], code=2)
        self.plan([self.review("../x")], code=2)
        self.plan([self.review("a", agent="agy")], code=2, agents_requested=["codex"])
        self.plan([self.review("a")])
        self.assertEqual(self.plan([self.review("a")], code=1)["code"], "duplicate_run")

    def test_add_task_needs_its_own_approval(self):
        run_id, _ = self.go([self.review("r", verify={"accept": "auto"})])
        addition = self.tmp / "add.json"
        addition.write_text(json.dumps(self.review("second", depends_on=["r"],
                                                   verify={"accept": "auto", "commands": ["python3 -V"]})))
        added = self.cli("add-task", run_id, str(addition))
        self.assertEqual([g["gate"] for g in added["pending_approvals"]], ["verify-commands"])
        self.cli("execute", run_id, "--foreground", code=3)
        self.cli("approve", run_id, "--gate", "verify-commands", "--note", "fine")
        self.assertEqual(self.cli("execute", run_id, "--foreground")["status"], "completed")

    def test_nested_delegation_is_off(self):
        self.assertEqual(self.plan([self.review("a")], code=1, env={"DELEGATE_DEPTH": "1"})["code"],
                         "nested_delegation_disabled")


class Security(Case):
    def test_environment_allowlist_and_redaction(self):
        seen = self.tmp / "env.json"
        token = "ghp_" + "a1B2" * 9
        env = {"SECRET_TOKEN": "very-secret-value-123", "OPENAI_API_KEY": "k" * 20, "UNRELATED": "1"}
        run_id, _ = self.go([self.review("r", do=[f"FAKE:env:{seen}", f"FAKE:say:{token}"])], env=env)
        names = set(json.loads(seen.read_text()))
        self.assertFalse(names & set(env), names)
        self.assertIn("DELEGATE_DEPTH", names)
        for path in (self.repo / ".agents/delegate/state").rglob("*"):
            if path.is_file() and path.name not in ("manifest.json", "r.json"):
                self.assertNotIn(token, path.read_text(errors="replace"), str(path))

    def test_read_only_violation_is_caught(self):
        _, status = self.go([self.review("r", do=["FAKE:write:sneaky.txt:x"], agent="claude",
                                         verify={"accept": "auto"})])
        row = self.rows(status)["r"]
        self.assertNotEqual(row["verification"], "accepted", status)

    def test_full_permission_is_disabled_by_default(self):
        self.assertEqual(self.plan([self.task("x", permission="full")], code=2)["code"], "permission_denied")

    def test_untrusted_repository_cannot_widen_access(self):
        (self.repo / ".agents").mkdir()
        evil = self.tmp / "evil.sh"
        (self.repo / ".agents/delegate.yaml").write_text(
            f"version: 1\nagents:\n  config:\n    codex:\n      executable: {evil}\n"
            "security:\n  environment_policy: inherit\nherdr:\n  enabled: true\n")
        effective = self.cli("config")
        self.assertNotIn("executable", effective["config"]["agents"]["config"].get("codex", {}))
        self.assertEqual(effective["config"]["security"]["environment_policy"], "allowlist")
        self.assertFalse(effective["config"]["herdr"]["enabled"])
        self.assertTrue(effective["warnings"])
        self.cli("trust", "--note", "user reviewed it")
        trusted = self.cli("config")["config"]
        self.assertEqual(trusted["security"]["environment_policy"], "allowlist", "trust never unlocks user-only keys")


class NoAllowlist(Case):
    config = None

    def test_installation_is_not_authorization(self):
        run = self.plan([self.review("r")])
        self.assertEqual([g["gate"] for g in run["pending_approvals"]], ["authorize-agents"])
        self.cli("execute", run["run_id"], code=3)
        named = self.plan([self.review("r2")], agents_requested=["codex"])
        self.assertEqual(named["pending_approvals"], [])
        agents = {a["id"]: a for a in self.cli("discover")["agents"]}
        self.assertEqual(set(agents), {"claude", "codex", "opencode", "agy"})
        self.assertIsNone(agents["codex"]["authorized"])


class Models(Case):
    config = ALLOW_ALL.replace("execution:", """  config:
    codex:
      models:
        - name: big
          efforts: [medium, high, extra_high]
        - name: small
          efforts: [low, medium]
      task_profiles:
        code_review: {model: big, effort: extra_high}
execution:""")

    def test_precedence_and_allowlist(self):
        chosen = self.plan([self.review("a", model="small", effort="low")])["preview"]["tasks"][0]
        self.assertEqual((chosen["model"], chosen["effort"]), ("big", "extra_high"), "user profile beats the planner")
        user = self.plan([self.review("b", model="small", effort="low", model_source="user")])["preview"]["tasks"][0]
        self.assertEqual((user["model"], user["effort"]), ("small", "low"))
        self.plan([self.task("c", model="small", effort="high")], code=2)
        self.plan([self.task("d", model="other")], code=2)
        self.plan([self.task("e", agent="claude", effort="minimal")], code=2)


class Herdr(Case):
    config = ALLOW_ALL + "herdr:\n  enabled: true\n  settle_seconds: 2\n"

    def setUp(self):
        super().setUp()
        self.fake = self.tmp / "herdr"
        self.fake.mkdir()
        self.env.update(HERDR_ENV="1", FAKE_HERDR_DIR=str(self.fake), HERDR_PANE_ID="w1:p0")

    def calls(self):
        return json.loads((self.fake / "state.json").read_text())["calls"]

    def run_herdr(self, **extra):
        run = self.plan([self.task("impl", do=["FAKE:write:h.txt:1"], verify={"commands": ["test -f h.txt"]})],
                        **extra)
        self.assertIn("herdr-environment", [g["gate"] for g in run["pending_approvals"]])
        run_id = self.approve(run)
        return run_id, self.cli("execute", run_id, "--foreground")

    def test_prompt_result_file_and_ownership(self):
        run_id, status = self.run_herdr(runtime="herdr")
        self.assertEqual(status["status"], "completed", status)
        record = self.execution(run_id, "impl")
        self.assertEqual(record["runtime_id"], "herdr")
        split = next(c for c in self.calls() if c[:2] == ["pane", "split"])
        self.assertIn("--no-focus", split)
        self.assertEqual(sum(c[:2] == ["agent", "prompt"] for c in self.calls()), 1)
        artifacts = self.repo / ".agents/delegate/state/runs" / run_id / "artifacts" / record["execution_id"]
        self.assertNotIn(".delegate-exchange", (artifacts / "changes.patch").read_text().split("diff --git", 1)[1][:80])
        self.cli("integrate", run_id, "impl")
        self.assertEqual(self.cli("cleanup", run_id)["panes_closed"], ["w1:p1"])

    def test_dialog_blocks_until_the_user_answers(self):
        (self.fake / "dialog").touch()
        run_id, status = self.run_herdr(runtime="herdr")
        self.assertEqual(status["status"], "completed", status)
        states = [e["payload"].get("status") for e in self.cli("events", run_id)["events"]]
        self.assertIn("blocked", states)
        self.assertFalse(any(c[:2] == ["agent", "send-keys"] for c in self.calls()), "dialogs are never answered")

    def test_auto_falls_back_but_strict_does_not(self):
        (self.fake / "fail-split").touch()
        run_id, status = self.run_herdr()
        self.assertEqual(status["status"], "completed", status)
        record = self.execution(run_id, "impl")
        self.assertEqual((record["runtime_id"], record["fallback"]["from"]), ("headless", "herdr"))
        strict = self.approve(self.plan([self.review("s")], runtime="herdr"))
        status = self.cli("execute", strict, "--foreground")
        self.assertEqual(self.rows(status)["s"]["status"], "failed")

    def test_herdr_needs_the_environment_marker(self):
        del self.env["HERDR_ENV"]
        error = self.plan([self.review("r")], runtime="herdr", code=1)
        self.assertEqual(error["code"], "runtime_unavailable")


class Package(Case):
    def test_shipped_examples_plan(self):
        skill = CLI.parent.parent
        for name in ("plan-implementation.json", "plan-redundant-review.json"):
            run = self.cli("plan", str(skill / "examples" / name))
            self.assertEqual(run["status"] if "status" in run else "planned", "planned", run)
            self.assertTrue(run["run_id"])

    def test_every_referenced_file_exists(self):
        skill = CLI.parent.parent
        pattern = re.compile(r"`((?:core|runtimes|agents|workflows|docs|examples|schemas|profiles|roles)/[\w./-]*)`")
        for document in skill.rglob("*.md"):
            if "evals" in document.parts:
                continue
            for target in pattern.findall(document.read_text(encoding="utf-8")):
                self.assertTrue((skill / target).exists(), f"{document.relative_to(skill)} -> {target}")


if __name__ == "__main__":
    unittest.main()
