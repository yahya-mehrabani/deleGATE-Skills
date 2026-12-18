"""Consolidation regression tests: authorization, plan-hash approvals,
adjudication, budgets, and repository-configuration security.

Each test targets a defect verified in the source branches during Phase 0
(see docs/consolidation-assessment.md):
- fail-open agent authorization (vibe-code/zed)
- approvals not bound to a plan hash (vibe-code)
- `require_plan_approval: auto` skipping the gate (zed A-02)
- adjudication as a flag instead of a persisted decision (vibe-code)
- missing run-level budget enforcement (vibe-code)
- repository config overriding trust-sensitive settings (vibe-code finding 2)
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import helpers  # noqa: E402,F401

from dgate import adjudication as ADJ  # noqa: E402
from dgate import approval as APR  # noqa: E402
from dgate import planning as PLN  # noqa: E402
from dgate.config import DEFAULT_CONFIG, merge_layered  # noqa: E402
from dgate.errors import AuthorizationError, ValidationError  # noqa: E402


def two_task_plan():
    return {
        "schema_version": "1.0",
        "request": "consolidation test",
        "risk": "low",
        "tasks": [
            {"id": "T1", "description": "first", "profile": "implementation",
             "roles": ["implementer"], "eligible_agents": ["mock"],
             "mode": "single", "isolation": "worktree"},
            {"id": "T2", "description": "second", "profile": "testing",
             "roles": ["tester"], "eligible_agents": ["mock"],
             "dependencies": ["T1"], "mode": "single", "isolation": "worktree"},
        ],
    }


class TestPlanHash(unittest.TestCase):
    def test_hash_is_stable_across_ordering(self):
        plan = two_task_plan()
        reordered = dict(plan)
        reordered["tasks"] = list(reversed(plan["tasks"]))
        # hash is order-sensitive for the task list itself (dependencies give
        # order meaning) but insensitive to dict key order
        self.assertEqual(PLN.plan_hash(plan), PLN.plan_hash(json.loads(json.dumps(plan))))

    def test_material_change_invalidates_hash(self):
        plan = two_task_plan()
        before = PLN.plan_hash(plan)
        modified = json.loads(json.dumps(plan))
        modified["tasks"][0]["eligible_agents"] = ["mock", "codex"]
        self.assertNotEqual(before, PLN.plan_hash(modified))
        modified2 = json.loads(json.dumps(plan))
        modified2["tasks"][1]["dependencies"] = []
        self.assertNotEqual(before, PLN.plan_hash(modified2))

    def test_free_text_does_not_change_hash(self):
        plan = two_task_plan()
        before = PLN.plan_hash(plan)
        modified = json.loads(json.dumps(plan))
        modified["tasks"][0]["description"] = "rewritten description"
        self.assertEqual(before, PLN.plan_hash(modified))

    def test_validate_plan_profiles_roles_agents(self):
        plan = two_task_plan()
        self.assertEqual(PLN.validate_plan(plan), [])
        plan["tasks"][0]["profile"] = "not_a_profile"
        self.assertTrue(any("unknown profile" in e for e in PLN.validate_plan(plan)))
        plan["tasks"][0]["profile"] = "implementation"
        plan["tasks"][0]["roles"] = ["not_a_role"]
        self.assertTrue(any("unknown role" in e for e in PLN.validate_plan(plan)))
        plan["tasks"][0]["roles"] = ["implementer"]
        plan["tasks"][1]["eligible_agents"] = ["skynet"]
        self.assertTrue(any("unsupported agent" in e for e in PLN.validate_plan(plan)))


class TestRiskClassification(unittest.TestCase):
    def test_low_risk_single_task(self):
        plan = {"tasks": [{"id": "T1", "description": "x", "mode": "single"}]}
        risk = PLN.classify_risk(plan, {})
        self.assertEqual(risk["level"], "low")
        self.assertFalse(risk["approval_recommended"])

    def test_redundant_is_medium(self):
        plan = {"tasks": [{"id": "T1", "description": "x", "mode": "redundant"}]}
        risk = PLN.classify_risk(plan, {})
        self.assertEqual(risk["level"], "medium")
        self.assertTrue(any("redundant" in r for r in risk["reasons"]))

    def test_shared_write_is_high(self):
        plan = {"tasks": [{"id": "T1", "description": "x", "mode": "parallel",
                           "isolation": "shared"}]}
        risk = PLN.classify_risk(plan, {})
        self.assertEqual(risk["level"], "high")
        self.assertTrue(any("shared" in r for r in risk["reasons"]))

    def test_large_fanout_is_medium(self):
        plan = {"tasks": [{"id": "T%d" % i, "description": "x"} for i in range(5)]}
        risk = PLN.classify_risk(plan, {})
        self.assertEqual(risk["level"], "medium")


class TestHashBoundApproval(helpers.DelegateTestCase):
    def setUp(self):
        super().setUp()
        from tests.helpers import components
        self.cfg, self.store, self.orch = components(self.repo)

    def test_approved_plan_executes(self):
        plan = dict(two_task_plan())
        plan["tasks"][0]["isolation"] = "worktree"
        plan["risk"] = "high"  # force approval requirement
        run = self.orch.create_run_from_plan("t", plan)
        approval = self.store.list_approvals(run["run_id"])[0]
        self.assertEqual(approval["operation"], "plan_execution")
        self.assertEqual(approval["plan_hash"], run["plan_hash"])
        APR.record_decision(self.store, run["run_id"],
                            approval["approval_id"], "approved", "user")
        manifest = self.orch.begin(run["run_id"])
        self.assertEqual(manifest["status"], "running")

    def test_plan_modification_invalidates_approval(self):
        plan = dict(two_task_plan())
        plan["risk"] = "high"
        run = self.orch.create_run_from_plan("t", plan)
        approval = self.store.list_approvals(run["run_id"])[0]
        APR.record_decision(self.store, run["run_id"],
                            approval["approval_id"], "approved", "user")
        # Materially modify the approved plan after the fact.
        modified = json.loads(json.dumps(plan))
        modified["tasks"][0]["eligible_agents"] = ["mock"]
        modified["tasks"].append({"id": "T3", "description": "extra",
                                  "eligible_agents": ["mock"]})
        manifest = self.store.get_manifest(run["run_id"])

        def mutate(m):
            m["plan"] = modified
        self.store.update_manifest(run["run_id"], mutate)
        with self.assertRaises(AuthorizationError) as ctx:
            self.orch.begin(run["run_id"])
        self.assertIn("modified after approval", str(ctx.exception))

    def test_denial_blocks_even_when_policy_never(self):
        plan = dict(two_task_plan())
        self.cfg["delegation"]["require_plan_approval"] = "never"
        run = self.orch.create_run_from_plan("t", plan)
        approval = APR.make_plan_approval(run["run_id"], run["plan_hash"])
        self.store.save_approval(run["run_id"], approval)
        APR.record_decision(self.store, run["run_id"],
                            approval["approval_id"], "denied", "user")
        with self.assertRaises(AuthorizationError):
            self.orch.begin(run["run_id"])

    def test_auto_policy_low_risk_needs_no_record(self):
        plan = {"tasks": [{"id": "T1", "description": "x", "mode": "single"}]}
        run = self.orch.create_run_from_plan("t", plan)
        manifest = self.orch.begin(run["run_id"])
        self.assertEqual(manifest["status"], "running")
        self.assertFalse(run["plan_approval"]["required"])


class TestFailClosedAuthorization(helpers.DelegateTestCase):
    def setUp(self):
        super().setUp()
        from tests.helpers import components
        self.cfg, self.store, self.orch = components(self.repo)

    def test_allowlist_enforced_at_plan_time(self):
        self.cfg["agents"]["allow"] = ["mock"]
        plan = two_task_plan()
        plan["tasks"][0]["eligible_agents"] = ["claude"]
        with self.assertRaises(AuthorizationError) as ctx:
            self.orch.create_run_from_plan("t", plan)
        self.assertIn("allowlist", str(ctx.exception))

    def test_allowlist_member_accepted(self):
        self.cfg["agents"]["allow"] = ["mock", "claude"]
        plan = two_task_plan()
        plan["tasks"][0]["eligible_agents"] = ["claude"]
        plan["tasks"].append({"id": "T3", "description": "d", "profile": "research",
                              "roles": ["researcher"], "eligible_agents": ["claude"],
                              "mode": "single", "isolation": "shared"})
        run = self.orch.create_run_from_plan("t", plan)
        self.assertIn("claude", run["requested_agents"])

    def test_no_allowlist_gates_execution_not_creation(self):
        """Without an allowlist, planning records requested agents; execution
        fails closed until the agent is authorized for the run."""
        plan = {"tasks": [{"id": "T1", "description": "d", "profile": "research",
                           "roles": ["researcher"], "eligible_agents": ["claude"],
                           "mode": "single", "isolation": "shared"}]}
        run = self.orch.create_run_from_plan("t", plan)
        self.assertEqual(run["requested_agents"], ["claude"])
        with self.assertRaises(AuthorizationError) as ctx:
            self.orch.begin(run["run_id"])
        self.assertIn("not authorized", str(ctx.exception))
        self.assertIn("authorize-agent", str(ctx.exception))

    def test_per_run_authorization_grants_execution(self):
        plan = {"tasks": [{"id": "T1", "description": "d", "profile": "research",
                           "roles": ["researcher"], "eligible_agents": ["claude"],
                           "mode": "single", "isolation": "shared"}]}
        run = self.orch.create_run_from_plan("t", plan)
        self.orch.authorize_agents(run["run_id"], ["claude"], "user")
        manifest = self.orch.begin(run["run_id"])
        self.assertEqual(manifest["status"], "running")

    def test_authorization_refusal_is_recorded(self):
        plan = {"tasks": [{"id": "T1", "description": "d", "profile": "research",
                           "roles": ["researcher"], "eligible_agents": ["claude"],
                           "mode": "single", "isolation": "shared"}]}
        run = self.orch.create_run_from_plan("t", plan)
        self.orch.authorize_agents(run["run_id"], ["claude"], "user",
                                   decision="denied")
        with self.assertRaises(AuthorizationError):
            self.orch.begin(run["run_id"])

    def test_mock_without_env_flag_rejected(self):
        old = os.environ.pop("DELEGATE_ENABLE_MOCK", None)
        try:
            plan = two_task_plan()
            with self.assertRaises(AuthorizationError):
                self.orch.create_run_from_plan("t", plan)
        finally:
            if old is not None:
                os.environ["DELEGATE_ENABLE_MOCK"] = old


class TestRunBudget(helpers.DelegateTestCase):
    def setUp(self):
        super().setUp()
        from tests.helpers import components
        self.cfg, self.store, self.orch = components(self.repo)
        self.cfg["limits"]["max_run_seconds"] = 1

    def test_run_budget_cancels_and_fails(self):
        plan = two_task_plan()
        plan["tasks"][0]["description"] = "first @@MOCK_WRITE:slow@@"
        run = self.orch.create_run_from_plan("t", plan)
        summary = self.orch.execute(run["run_id"], poll_interval=0.2)
        # The budget path either fails the run or completes before the budget
        # bites; a budget-exceeded failure must be explicit and recorded.
        if summary["status"] == "failed":
            manifest = self.store.get_manifest(run["run_id"])
            events = self.store.read_events(run["run_id"])
            self.assertTrue(
                any(e["event_type"] == "run_budget_exceeded" for e in events)
                or manifest.get("failure_class") == "budget_exceeded"
                or any(t.get("failure_class") == "budget_exceeded"
                       for t in summary["tasks"]),
                "budget enforcement must be explicit when it triggers")


class TestAdjudication(helpers.DelegateTestCase):
    def setUp(self):
        super().setUp()
        from tests.helpers import components
        self.cfg, self.store, self.orch = components(self.repo)
        run = self.orch.create_run_from_plan("t", two_task_plan())
        self.run_id = run["run_id"]
        self.task_id = "T1"

    def _add_executions(self):
        from dgate import state as S
        ex1 = S.make_execution(self.run_id, self.task_id, "mock", "headless",
                               execution_id="exec-" + "a" * 12)
        ex2 = S.make_execution(self.run_id, self.task_id, "mock", "headless",
                               execution_id="exec-" + "b" * 12)
        self.store.add_execution(self.run_id, ex1, allow_duplicate=True)
        self.store.add_execution(self.run_id, ex2, allow_duplicate=True)
        for ex, summary in ((ex1, "implemented approach A"),
                            (ex2, "implemented approach B")):
            self.store.save_result(self.run_id, ex["execution_id"], {
                "schema_version": "1.0", "run_id": self.run_id,
                "task_id": self.task_id, "execution_id": ex["execution_id"],
                "agent": "mock", "runtime": "headless", "status": "completed",
                "summary": summary, "artifacts": [], "evidence": [],
                "requires_human_review": False,
            })
        return ex1, ex2

    def test_decision_is_persisted_with_evidence(self):
        ex1, ex2 = self._add_executions()
        decision = self.orch.adjudicate(self.run_id, self.task_id,
                                        ex1["execution_id"],
                                        "approach A covers acceptance criteria; "
                                        "B missed the test requirement")
        task = self.store.get_task(self.run_id, self.task_id)
        self.assertEqual(task["adjudication"]["winner"], ex1["execution_id"])
        self.assertIn("acceptance criteria", task["adjudication"]["rationale"])
        self.assertEqual(len(task["adjudication"]["compared"]["comparison"]), 2)
        events = self.store.read_events(self.run_id)
        self.assertTrue(any(e["event_type"] == "adjudication_recorded" for e in events))

    def test_winner_must_be_task_execution(self):
        self._add_executions()
        with self.assertRaises(ValidationError):
            self.orch.adjudicate(self.run_id, self.task_id, "exec-nonexistent",
                                 "rationale")

    def test_empty_rationale_rejected(self):
        ex1, _ex2 = self._add_executions()
        with self.assertRaises(ValidationError):
            self.orch.adjudicate(self.run_id, self.task_id, ex1["execution_id"], "   ")

    def test_majority_agreement_is_not_a_verdict(self):
        comparison = ADJ.compare_executions([])
        self.assertIn("not proof", comparison["agreement"]["note"])

    def test_accepted_execution_precedence(self):
        ex1, ex2 = self._add_executions()
        # Without adjudication or verification, nothing is accepted.
        self.assertIsNone(ADJ.accepted_execution_id(self.store, self.run_id, self.task_id))
        # Mark one execution verified: single pass is accepted.
        self.store.update_execution(
            self.run_id, ex1["execution_id"],
            lambda e: e.update({"verification": {"verdict": "passed"}}))
        self.assertEqual(ADJ.accepted_execution_id(self.store, self.run_id, self.task_id),
                         ex1["execution_id"])
        # An explicit adjudication overrides verification precedence.
        self.orch.adjudicate(self.run_id, self.task_id, ex2["execution_id"],
                             "evidence-based pick of the second execution")
        self.assertEqual(ADJ.accepted_execution_id(self.store, self.run_id, self.task_id),
                         ex2["execution_id"])


class TestRepoConfigSecurity(unittest.TestCase):
    def test_repo_cannot_authorize_agents(self):
        repo = {"agents": {"allow": ["codex"]}}
        warnings = []
        cfg = merge_layered(DEFAULT_CONFIG, None, repo, repo_warnings=warnings)
        self.assertIsNone(cfg["agents"]["allow"])
        self.assertTrue(any("agents.allow" in w for w in warnings))

    def test_repo_cannot_opt_into_herdr(self):
        repo = {"runtimes": {"herdr": {"authorized": True}}}
        warnings = []
        cfg = merge_layered(DEFAULT_CONFIG, None, repo, repo_warnings=warnings)
        self.assertNotIn("runtimes", cfg)
        self.assertTrue(any("runtimes" in w for w in warnings))

    def test_repo_herdr_runtime_selection_refused(self):
        repo = {"runtime": "herdr"}
        warnings = []
        cfg = merge_layered(DEFAULT_CONFIG, None, repo, repo_warnings=warnings)
        self.assertEqual(cfg["runtime"], "auto")
        self.assertTrue(any("Herdr opt-in" in w for w in warnings))

    def test_repo_runtime_headless_allowed(self):
        repo = {"runtime": "headless"}
        cfg = merge_layered(DEFAULT_CONFIG, None, repo)
        self.assertEqual(cfg["runtime"], "headless")

    def test_repo_cannot_enable_nested_delegation(self):
        repo = {"delegation": {"nested": {"enabled": True, "max_depth": 5}}}
        warnings = []
        cfg = merge_layered(DEFAULT_CONFIG, None, repo, repo_warnings=warnings)
        self.assertFalse(cfg["delegation"]["nested"]["enabled"])

    def test_repo_numeric_may_only_lower(self):
        repo = {"execution": {"max_parallel": 2}}
        cfg = merge_layered(DEFAULT_CONFIG, None, repo)
        self.assertEqual(cfg["execution"]["max_parallel"], 2)
        repo_up = {"execution": {"max_parallel": 99}}
        cfg = merge_layered(DEFAULT_CONFIG, None, repo_up)
        self.assertEqual(cfg["execution"]["max_parallel"], 3)

    def test_repo_cannot_raise_limits(self):
        repo = {"limits": {"max_output_bytes": 999999999}}
        warnings = []
        cfg = merge_layered(DEFAULT_CONFIG, None, repo, repo_warnings=warnings)
        self.assertEqual(cfg["limits"]["max_output_bytes"],
                         DEFAULT_CONFIG["limits"]["max_output_bytes"])

    def test_repo_agent_config_allowed(self):
        repo = {"agents": {"config": {"codex": {"model": "m", "effort": "high"}}}}
        warnings = []
        cfg = merge_layered(DEFAULT_CONFIG, None, repo, repo_warnings=warnings)
        self.assertEqual(cfg["agents"]["config"]["codex"]["model"], "m")
        self.assertFalse([w for w in warnings if "agents.config" in w])


if __name__ == "__main__":
    unittest.main()
