"""Orchestration engine: scheduling, execution, polling, cancellation.

The Skill (LLM) owns planning, decomposition, agent/role selection intent, and
result evaluation. This module owns the deterministic mechanics: dependency-
aware scheduling, concurrency limits, duplicate prevention, process lifecycle,
state transitions, event recording, and result finalization.
"""

import os
import re
import time

from . import adjudication as ADJ
from . import approval as APR
from . import artifacts as ART
from . import planning as PLN
from . import results as RES
from . import roles as ROLES
from . import vocabulary as V
from .adapters import base as adapters
from .errors import (AuthorizationError, ConflictError, NotFoundError,
                     RuntimeErrorError, TimeoutErrorError, ValidationError)
from .runtimes import base as runtimes
from .runtimes import selection as RTSEL
from . import ids as IDS
from . import state as S

PLAN_TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

ACTIVE_EXECUTION_STATES = ("created", "starting", "submitted", "running",
                           "blocked", "unknown")

EVENTS = {
    "scheduled": "task_scheduled",
    "process_started": "process_started",
    "input_submitted": "input_submitted",
    "execution_failed": "execution_failed",
    "execution_timed_out": "execution_timed_out",
    "cancellation_requested": "cancellation_requested",
    "verification_completed": "verification_completed",
    "artifact_collected": "artifact_collected",
    "recovery_performed": "recovery_performed",
}


def validate_plan(plan):
    """Structural validation of a plan document (Skill-produced)."""
    errors = []
    if not isinstance(plan, dict):
        return ["plan must be an object"]
    if plan.get("schema_version") not in (None, V.PLAN_SCHEMA_VERSION):
        errors.append("unsupported plan schema_version %r" % plan.get("schema_version"))
    tasks = plan.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        errors.append("plan.tasks must be a non-empty list")
        return errors
    seen = set()
    for i, task in enumerate(tasks):
        tid = task.get("id") or task.get("task_id")
        if not tid or not PLAN_TASK_ID_RE.match(str(tid)):
            errors.append("tasks[%d]: id %r must match %s" % (i, tid, PLAN_TASK_ID_RE.pattern))
        elif tid in seen:
            errors.append("tasks[%d]: duplicate id %r" % (i, tid))
        seen.add(tid)
        if not task.get("description"):
            errors.append("tasks[%d] (%s): description is required" % (i, tid))
        mode = task.get("mode", "single")
        if mode not in ("single", "redundant", "parallel"):
            errors.append("tasks[%d] (%s): invalid mode %r" % (i, tid, mode))
        for dep in task.get("dependencies") or []:
            if dep not in seen:
                errors.append("tasks[%d] (%s): depends on unknown/unordered task %r"
                              % (i, tid, dep))
        if task.get("redundancy_count") is not None and \
                (not isinstance(task["redundancy_count"], int) or task["redundancy_count"] < 2):
            errors.append("tasks[%d] (%s): redundancy_count must be >= 2" % (i, tid))
    return errors


class Orchestrator(object):

    def __init__(self, repo_root, config, store, skill_root):
        self.repo_root = repo_root
        self.config = config
        self.store = store
        self.library = ROLES.DefinitionLibrary(
            skill_root, repo_root,
            trust_repo_definitions=(config.get("security") or {}).get("repository_instructions"))

    # ------------------------------------------------------------------ run

    def create_run_from_plan(self, request, plan, *, parent_run_id=None):
        self._check_nested_delegation(parent_run_id)
        errors = PLN.validate_plan(plan)
        if errors:
            raise ValidationError("invalid plan: %s" % "; ".join(errors),
                                  details={"errors": errors})
        requested_agents = self._check_agent_authorization(plan)
        depth = self._current_depth(parent_run_id)
        run = S.make_run(request=request, plan=plan, parent_run_id=parent_run_id,
                         delegation_depth=depth)
        run["status"] = "planned"
        # The canonical plan hash is the approval identity (spec 10.6-10.7):
        # approvals are bound to it and re-validated at execution time.
        run["plan_hash"] = PLN.plan_hash(plan)
        if requested_agents:
            run["requested_agents"] = sorted(requested_agents)
        approval_required, reason = self.plan_approval_required(plan)
        run["plan_approval"] = {"required": approval_required, "reason": reason}
        self.store.create_run(run)
        for spec in plan["tasks"]:
            task = S.make_task(
                run["run_id"],
                spec.get("description"),
                profile=spec.get("profile"),
                roles=spec.get("roles") or [],
                objective=spec.get("objective") or spec.get("description"),
                acceptance_criteria=spec.get("acceptance_criteria") or [],
                dependencies=[str(d) for d in (spec.get("dependencies") or [])],
                eligible_agents=spec.get("eligible_agents") or spec.get("agents") or [],
                mode=spec.get("mode", "single"),
                isolation=spec.get("isolation"),
                expected_artifacts=spec.get("expected_artifacts") or [],
                verification=spec.get("verification") or {},
                task_id=str(spec.get("id") or spec.get("task_id")),
            )
            if spec.get("redundancy_count"):
                task["redundancy_count"] = spec["redundancy_count"]
            if spec.get("requested_model"):
                task["requested_model"] = spec["requested_model"]
            if spec.get("requested_effort"):
                task["requested_effort"] = spec["requested_effort"]
            self.store.add_task(run["run_id"], task)
        if approval_required:
            approval = APR.make_plan_approval(
                run["run_id"], run["plan_hash"],
                risk=PLN.classify_risk(plan, self.config)["level"], reason=reason)
            self.store.save_approval(run["run_id"], approval)
            self.store.update_manifest(run["run_id"], lambda m: m.update({"status": "awaiting_approval"}))
        return run

    def _check_nested_delegation(self, parent_run_id):
        nested = ((self.config.get("delegation") or {}).get("nested") or {})
        env_depth = int(os.environ.get("DELEGATE_NESTING_DEPTH") or 0)
        if env_depth > 0 or parent_run_id:
            if not nested.get("enabled"):
                raise AuthorizationError(
                    "nested delegation is disabled by default; enable "
                    "delegation.nested.enabled with explicit controls to delegate "
                    "from within a delegate execution")
            if env_depth + 1 > int(nested.get("max_depth", 0)):
                raise AuthorizationError(
                    "nested delegation depth limit exceeded (current %d, max %s)"
                    % (env_depth, nested.get("max_depth")))

    def _current_depth(self, parent_run_id):
        env_depth = int(os.environ.get("DELEGATE_NESTING_DEPTH") or 0)
        if parent_run_id:
            parent = self.store.get_manifest(parent_run_id)
            return int(parent.get("delegation_depth") or 0) + 1
        return env_depth

    def _check_agent_authorization(self, plan):
        """Validate agent references at plan time (spec 2.5, 7.1, 7.3).

        An explicit `agents.allow` list is the authorization boundary and is
        enforced immediately. Without one, default discovery enumerates
        supported+installed agents but authorizes NONE of them by
        installation alone: the requested agents are recorded on the run and
        enforcement happens at `begin()` (execution time), so the user can
        authorize them per run in between. `mock` is a test fixture and is
        only usable when DELEGATE_ENABLE_MOCK=1.
        """
        allow = (self.config.get("agents") or {}).get("allow")
        requested = set()
        for spec in plan.get("tasks") or []:
            for agent_id in spec.get("eligible_agents") or spec.get("agents") or []:
                if agent_id not in V.KNOWN_AGENT_IDS:
                    raise ValidationError("plan references unsupported agent %r" % agent_id)
                if agent_id == "mock" and os.environ.get("DELEGATE_ENABLE_MOCK") != "1":
                    raise AuthorizationError(
                        "plan references agent 'mock' which is only available "
                        "when explicitly enabled (DELEGATE_ENABLE_MOCK=1)")
                requested.add(agent_id)
                if allow is not None and agent_id not in allow:
                    raise AuthorizationError(
                        "plan references agent %r which is not in the configured "
                        "allowlist; installation does not imply authorization" % agent_id)
        return requested

    def _run_authorized_agents(self, run_id):
        """Agents explicitly authorized for a run via approval records."""
        if run_id is None:
            return set()
        try:
            approvals = self.store.list_approvals(run_id)
        except Exception:
            return set()
        authorized = set()
        for approval in approvals:
            if approval.get("operation") != "agent_authorization":
                continue
            if approval.get("decision") != "approved":
                continue
            scope = approval.get("scope") or {}
            for agent_id in scope.get("agents") or []:
                authorized.add(agent_id)
        return authorized

    def authorize_agents(self, run_id, agent_ids, decided_by="user",
                         *, decision="approved", reason=None):
        """Record an explicit per-run agent authorization (or refusal).

        Authorization is an approval-scoped decision bound to this run only;
        it never mutates user-level configuration.
        """
        for agent_id in agent_ids:
            if agent_id not in V.KNOWN_AGENT_IDS:
                raise ValidationError("unsupported agent %r" % agent_id)
        approval = APR.make_operation_approval(
            run_id, "agent_authorization",
            risk="medium" if decision == "approved" else "low",
            reason=reason or "explicit per-run agent authorization",
            requested_by="user", scope={"agents": sorted(set(agent_ids))})
        self.store.save_approval(run_id, approval)
        APR.record_decision(self.store, run_id, approval["approval_id"],
                            decision, decided_by)
        return approval

    def _enforce_agent_authorization(self, run_id):
        """Execution-time authorization gate (fail closed).

        Every agent referenced by any task must be authorized through the
        user-level allowlist or an explicit per-run authorization record.
        """
        allow = (self.config.get("agents") or {}).get("allow")
        if allow is not None:
            return  # create-time check already enforced membership
        per_run = self._run_authorized_agents(run_id)
        unauthorized = set()
        for task in self.store.list_tasks(run_id):
            for agent_id in task.get("eligible_agents") or []:
                if agent_id == "mock" and os.environ.get("DELEGATE_ENABLE_MOCK") == "1":
                    continue
                if agent_id not in per_run:
                    unauthorized.add(agent_id)
        if unauthorized:
            raise AuthorizationError(
                "agents %s are not authorized for run %s: installation does not "
                "imply authorization. Configure agents.allow in user-level "
                "configuration or authorize explicitly for this run "
                "(delegate authorize-agent)."
                % (", ".join(sorted(unauthorized)), run_id),
                details={"unauthorized": sorted(unauthorized), "run_id": run_id})

    def plan_approval_required(self, plan):
        """Risk-aware approval requirement (spec 10.6-10.7).

        `auto` evaluates the plan's risk classification; it never skips the
        check silently — low-risk plans simply do not require a record.
        """
        policy = (self.config.get("delegation") or {}).get("require_plan_approval", "auto")
        if policy == "always":
            return True, "policy requires plan approval"
        if policy == "never":
            return False, "policy waives plan approval"
        risk = PLN.classify_risk(plan, self.config)
        if risk["approval_recommended"]:
            return True, "risk %s: %s" % (risk["level"], "; ".join(risk["reasons"]) or "elevated risk")
        return False, "low-risk plan under auto policy"

    def approve(self, run_id, approval_id, decision, decided_by, *, note=None):
        """Record an approval decision; execution re-validates the plan hash."""
        approval = APR.record_decision(self.store, run_id, approval_id,
                                       decision, decided_by, note=note)
        return approval

    # ------------------------------------------------------------- selection

    def select_model_effort(self, agent_id, task):
        """Deterministic model/effort selection (spec 8.2 precedence).

        Returns (model, effort, reason).
        """
        acfg = ((self.config.get("agents") or {}).get("config") or {}).get(agent_id) or {}
        if task.get("requested_model") or task.get("requested_effort"):
            return (task.get("requested_model"), task.get("requested_effort"),
                    "explicit user instruction for this task")
        profiles = acfg.get("task_profiles") or {}
        profile_cfg = profiles.get(task.get("profile") or "")
        if profile_cfg:
            return (profile_cfg.get("model"), profile_cfg.get("effort"),
                    "agent task_profiles configuration for profile %r" % task.get("profile"))
        if acfg.get("model") or acfg.get("effort"):
            return (acfg.get("model"), acfg.get("effort"),
                    "agent fixed model/effort configuration")
        return None, None, "agent default (adapter decides)"

    def _authorized_installed_agents(self):
        """Discovery + eligibility (fail closed).

        Discovery enumerates supported and installed agents. Eligibility
        additionally requires authorization: an explicit user-level allowlist,
        or — when no allowlist is configured — nothing (the caller must use
        per-run authorization; default discovery never authorizes).
        """
        allow = (self.config.get("agents") or {}).get("allow")
        descriptors = {d["id"]: d for d in adapters.discover_agents()}
        eligible = []
        mock_enabled = os.environ.get("DELEGATE_ENABLE_MOCK") == "1"
        for agent_id in sorted(descriptors):
            if agent_id == "mock" and not mock_enabled:
                continue  # test fixture: never eligible through discovery
            d = descriptors[agent_id]
            if allow is not None and agent_id not in allow:
                continue
            if not d.get("installed"):
                continue
            eligible.append(agent_id)
        return eligible, descriptors

    # ------------------------------------------------------------- execution

    def active_executions(self, run_id):
        return [ex for ex in self.store.list_executions(run_id)
                if ex.get("status") in ACTIVE_EXECUTION_STATES]

    def agent_in_flight(self, run_id):
        counts = {}
        for ex in self.active_executions(run_id):
            counts[ex["agent_id"]] = counts.get(ex["agent_id"], 0) + 1
        return counts

    def ready_tasks(self, run_id):
        """Tasks whose dependencies are completed and not verification-failed."""
        tasks = self.store.list_tasks(run_id)
        by_id = {t["task_id"]: t for t in tasks}
        ready = []
        for task in tasks:
            if task["status"] not in ("pending", "ready"):
                continue
            deps_ok = True
            for dep in task.get("dependencies") or []:
                dep_task = by_id.get(dep)
                if dep_task is None or dep_task["status"] != "completed" \
                        or dep_task.get("verification_status") == "failed":
                    deps_ok = False
                    break
            if deps_ok:
                ready.append(task)
        return ready

    def begin(self, run_id):
        """Validate authorization + approval gates, transition run to running.

        The plan approval is hash-bound: the currently computed hash of the
        approved plan must match the approved record's hash, so any material
        plan modification invalidates prior approvals.
        """
        manifest = self.store.get_manifest(run_id)
        if manifest["status"] in V.TERMINAL_RUN_STATES:
            raise ConflictError("run %s is already terminal (%s)" % (run_id, manifest["status"]))
        self._enforce_agent_authorization(run_id)
        policy = (self.config.get("delegation") or {}).get("require_plan_approval", "auto")
        plan = manifest.get("plan") or {}
        ph = PLN.plan_hash(plan) if plan else manifest.get("plan_hash")
        risk = PLN.classify_risk(plan, self.config) if plan else \
            {"level": "high", "reasons": ["plan unavailable"], "approval_recommended": True}
        gate = APR.require_plan_approval(self.store, run_id, plan, policy,
                                         risk_info=risk,
                                         approved_plan_hash=manifest.get("plan_hash"))
        if gate.get("required"):
            # A hash mismatch means the approved plan no longer matches the
            # run's plan: the stale approval does not satisfy the gate.
            if manifest.get("plan_hash") and gate.get("plan_hash") != manifest["plan_hash"]:
                raise AuthorizationError(
                    "plan approval is bound to plan hash %s but the run's plan "
                    "hash is %s; the plan was modified after approval — re-approve "
                    "the current plan" % (gate.get("plan_hash"), manifest["plan_hash"]),
                    details={"approved_hash": gate.get("plan_hash"),
                             "current_hash": manifest.get("plan_hash")})
        if manifest["status"] in ("created", "planned", "awaiting_approval"):
            self.store.update_manifest(run_id, lambda m: m.update({"status": "running"}))
        return self.store.get_manifest(run_id)

    def execute(self, run_id, *, wait=True, max_seconds=None, poll_interval=None):
        """Schedule and drive executions until quiescent (or non-waiting).

        Enforces the configured run-duration budget (limits.max_run_seconds):
        when the budget is exhausted, active executions are cancelled and the
        run is finalized as failed with failure_class budget_exceeded.
        """
        self.begin(run_id)
        execution_cfg = self.config.get("execution") or {}
        poll_interval = poll_interval or execution_cfg.get("poll_interval_seconds", 2)
        deadline = time.time() + max_seconds if max_seconds else None
        run_budget = ((self.config.get("limits") or {}).get("max_run_seconds") or 0)
        budget_deadline = time.time() + run_budget if run_budget else None
        if not wait:
            scheduled = self._schedule_pass(run_id)
            return {"scheduled": scheduled}
        while True:
            scheduled = self._schedule_pass(run_id)
            self._poll_pass(run_id)
            active = self.active_executions(run_id)
            ready = self.ready_tasks(run_id)
            if not active and not scheduled and not ready:
                break
            if deadline and time.time() > deadline:
                raise TimeoutErrorError(
                    "orchestrator wait budget exceeded; executions may still be active",
                    details={"active": [e["execution_id"] for e in active]})
            if budget_deadline and time.time() > budget_deadline:
                self.store.record_event(
                    run_id, "run_budget_exceeded",
                    payload={"max_run_seconds": run_budget,
                             "active": [e["execution_id"] for e in active]})
                for execution in active:
                    self.cancel_execution(run_id, execution["execution_id"],
                                          reason="run duration budget exceeded")
                for task in self.store.list_tasks(run_id):
                    if task["status"] in ("pending", "ready", "running", "blocked"):
                        self.store.update_task(
                            run_id, task["task_id"],
                            lambda t: t.update({"status": "failed",
                                                "failure_class": "budget_exceeded"}),
                            force=True)
                self.store.update_manifest(
                    run_id, lambda m: m.update({"status": "failed",
                                                "failure_class": "budget_exceeded"}))
                return self.run_summary(run_id)
            time.sleep(poll_interval)
        self._finalize_run(run_id)
        return self.run_summary(run_id)

    def _finalize_run(self, run_id):
        """Move a quiescent run to a terminal state based on task outcomes."""
        manifest = self.store.get_manifest(run_id)
        if manifest["status"] in V.TERMINAL_RUN_STATES:
            return
        tasks = self.store.list_tasks(run_id)
        if any(t["status"] in ("running", "ready", "pending", "blocked") for t in tasks):
            return
        statuses = {t["status"] for t in tasks}
        new_status = "completed" if statuses <= {"completed", "cancelled"} else "failed"
        self.store.update_manifest(
            run_id, lambda m: m.update({"status": new_status,
                                        "summary": self._summarize_tasks(tasks)}))

    def _summarize_tasks(self, tasks):
        completed = sum(1 for t in tasks if t["status"] == "completed")
        failed = [t["task_id"] for t in tasks if t["status"] == "failed"]
        parts = ["%d/%d tasks completed" % (completed, len(tasks))]
        if failed:
            parts.append("failed: %s" % ", ".join(failed))
        return "; ".join(parts)

    def _schedule_pass(self, run_id):
        """Start executions for ready tasks within concurrency limits."""
        execution_cfg = self.config.get("execution") or {}
        max_parallel = execution_cfg.get("max_parallel", 3)
        active = self.active_executions(run_id)
        scheduled = []
        in_flight = self.agent_in_flight(run_id)
        for task in self.ready_tasks(run_id):
            if len(active) >= max_parallel:
                break
            try:
                plan = self._plan_task_executions(run_id, task, active, in_flight)
            except (AuthorizationError, RuntimeErrorError) as exc:
                self.store.update_task(
                    run_id, task["task_id"],
                    lambda t: t.update({"status": "blocked",
                                        "failure_class": "runtime_unavailable"}))
                self.store.record_event(
                    run_id, "task_blocked", task_id=task["task_id"],
                    payload={"reason": str(exc.message)[:500]})
                continue
            for spec in plan:
                if len(active) >= max_parallel:
                    break
                try:
                    execution = self._create_and_start(run_id, task, spec)
                except ConflictError as exc:
                    self.store.update_task(
                        run_id, task["task_id"],
                        lambda t: t.update({"status": "blocked",
                                            "failure_class": "shared_directory_conflict"}))
                    self.store.record_event(
                        run_id, "task_blocked", task_id=task["task_id"],
                        payload={"reason": str(exc.message)[:500]})
                    continue
                active.append(execution)
                in_flight[execution["agent_id"]] = in_flight.get(execution["agent_id"], 0) + 1
                scheduled.append(execution["execution_id"])
        return scheduled

    def _plan_task_executions(self, run_id, task, active, in_flight):
        """Decide how many executions a task needs and on which agents."""
        eligible = self._resolve_eligible_agents(run_id, task)
        if not eligible:
            raise AuthorizationError(
                "task %s has no eligible agent: eligible=%s authorized+installed=%s"
                % (task["task_id"], task.get("eligible_agents"),
                   self._authorized_installed_agents()[0]),
                details={"task_id": task["task_id"]})
        count = 1
        group = None
        if task.get("mode") == "redundant":
            count = int(task.get("redundancy_count") or 2)
            group = "rg-%s" % task["task_id"]
        chosen = []
        # Prefer distinct agents for independent redundant execution.
        for agent_id in eligible:
            if len(chosen) >= count:
                break
            per_agent_limit = self.config.get("agents", {}).get("max_concurrency", {}).get(agent_id)
            if per_agent_limit and in_flight.get(agent_id, 0) >= per_agent_limit:
                continue
            chosen.append(agent_id)
        if len(chosen) < count and count > 1:
            # Reuse agents only when insufficient distinct agents are eligible;
            # each execution still gets its own execution ID and process.
            i = 0
            while len(chosen) < count and eligible:
                chosen.append(eligible[i % len(eligible)])
                i += 1
        return [{"agent_id": a, "redundancy_group": group,
                 "independent": chosen.count(a) == 1}
                for a in chosen]

    def _resolve_eligible_agents(self, run_id, task):
        """Candidates = authorized installed agents + per-run authorizations."""
        eligible, _descriptors = self._authorized_installed_agents()
        per_run = self._run_authorized_agents(run_id)
        mock_enabled = os.environ.get("DELEGATE_ENABLE_MOCK") == "1"
        candidates = set(eligible) | (per_run & set(V.KNOWN_AGENT_IDS))
        if mock_enabled:
            candidates.add("mock")
        if task.get("eligible_agents"):
            wanted = [a for a in task["eligible_agents"] if a in candidates]
            return wanted
        return sorted(candidates)

    def _create_and_start(self, run_id, task, spec):
        """Create the execution record, prepare isolation + prompt, and start."""
        runtime_id, runtime_reason, fallback_from = RTSEL.select_runtime(
            self.config, spec["agent_id"], task)
        runtime = runtimes.build_registry()[runtime_id]
        isolation = task.get("isolation") or self.config.get("execution", {}).get("isolation", "worktree")
        working_dir = self.repo_root
        worktree_info = None
        modifies = _task_modifies_repo(task)
        # The execution ID is fixed before isolation is prepared so redundant
        # executions of one task get execution-scoped worktree paths/branches
        # and never collide.
        execution_id = IDS.new_execution_id()
        if modifies and isolation == "worktree":
            from . import worktree as WT
            worktree_info = WT.create(self.repo_root, run_id, task["task_id"],
                                      execution_id=execution_id)
            working_dir = worktree_info["worktree"]
        elif modifies and isolation == "shared":
            active_same = [ex for ex in self.active_executions(run_id)
                           if ex.get("working_dir") == self.repo_root]
            if active_same:
                raise ConflictError(
                    "task %s cannot share the working directory with active "
                    "execution %s without a coordination strategy"
                    % (task["task_id"], active_same[0]["execution_id"]))
        model, effort, reason = self.select_model_effort(spec["agent_id"], task)
        role = (task.get("roles") or [None])[0]
        execution = S.make_execution(
            run_id, task["task_id"], spec["agent_id"], runtime_id,
            role=role, profile=task.get("profile"),
            requested_model=model, requested_effort=effort,
            selection_reason="%s; runtime: %s" % (reason, runtime_reason),
            working_dir=working_dir,
            worktree={"branch": worktree_info["branch"], "base_commit": worktree_info["base_commit"],
                      "path": worktree_info["worktree"]} if worktree_info else None,
            redundancy_group=spec.get("redundancy_group"),
            execution_id=execution_id,
        )
        execution["runtime_fallback_from"] = fallback_from
        # Redundant mode intentionally runs several concurrent executions of
        # the same task; the duplicate guard only covers accidental re-runs.
        self.store.add_execution(run_id, execution,
                                 allow_duplicate=task.get("mode") == "redundant")
        task_now = self.store.get_task(run_id, task["task_id"])
        if task_now["status"] == "pending":
            self.store.update_task(run_id, task["task_id"],
                                   lambda t: t.update({"status": "ready"}))
        prompt_text, _sections = self.compose_prompt_for_task(run_id, task, execution)
        prompt_file = os.path.join(self.store.run_dir(run_id), "artifacts",
                                   execution["execution_id"], "prompt.md")
        limits = self.config.get("limits") or {}
        meta, prompt_file_abs, _warn = ART.collect_inline(
            self.store, run_id, task["task_id"], execution["execution_id"],
            prompt_text, "prompt", source="orchestrator", trust="orchestrator",
            name="prompt.md", limits=limits)
        execution = self.store.update_execution(
            run_id, execution["execution_id"],
            lambda ex: ex.update({"status": "starting", "prompt_file": meta["path"]}),
            event_type=EVENTS["scheduled"])
        try:
            updates = runtime.start(execution, task, prompt_file_abs, self.config, self.store)
        except Exception as exc:
            def mark_failed(ex):
                ex["status"] = "failed"
                ex["failure_class"] = "startup_failure"
                ex["errors"] = ex.get("errors", []) + [str(exc)[:500]]
            self.store.update_execution(run_id, execution["execution_id"], mark_failed,
                                        event_type=EVENTS["execution_failed"],
                                        event_payload={"error": str(exc)[:500]})
            raise
        updates["status"] = "submitted"
        execution = self.store.update_execution(
            run_id, execution["execution_id"], lambda ex: ex.update(updates),
            event_type=EVENTS["process_started"],
            event_payload={"pid": (updates.get("process") or {}).get("pid"),
                           "argv": updates.get("argv")})
        self.store.update_task(run_id, task["task_id"],
                               lambda t: t.update({"status": "running"}))
        return execution

    def compose_prompt_for_task(self, run_id, task, execution=None):
        repo_context = None
        if execution and execution.get("worktree"):
            repo_context = ("You are working in an isolated git worktree on branch "
                            "%s based on commit %s. Commit or leave changes in the "
                            "working tree; the orchestrator collects the diff."
                            % (execution["worktree"]["branch"],
                               execution["worktree"]["base_commit"][:12]))
        constraints = []
        if task.get("isolation") == "worktree":
            constraints.append("Do not run destructive git commands (push, reset --hard, clean).")
        return ROLES.compose_prompt(task, execution or {}, self.library,
                                    repo_context=repo_context, constraints=constraints or None)

    # ------------------------------------------------------------------ poll

    def _poll_pass(self, run_id):
        registry = runtimes.build_registry()
        for execution in self.active_executions(run_id):
            if execution.get("status") == "created":
                continue
            runtime = registry[execution["runtime_id"]]
            updates, normalized, payload = runtime.poll(execution, self.config, self.store)
            if normalized == "timed_out":
                self._handle_timeout(run_id, execution)
                continue
            if normalized == "running":
                if updates:
                    self.store.update_execution(run_id, execution["execution_id"],
                                                lambda ex: ex.update(updates))
                continue
            if normalized in ("completed", "failed", "blocked", "unknown"):
                # Process is gone: finalize from captured output.
                exit_code = (updates.get("process") or {}).get("exit_code")
                self._finalize(run_id, execution, exit_code, payload)
            elif normalized == "blocked":
                self.store.update_execution(run_id, execution["execution_id"],
                                            lambda ex: ex.update({"status": "blocked"}))

    def _finalize(self, run_id, execution, exit_code, payload):
        """Interpret a finished process: persist result, artifacts, task status."""
        parsed = (payload or {}).get("parsed") or {}
        output = (payload or {}).get("output") or {}
        status = parsed.get("status", "unknown")
        if status == "completed" and exit_code not in (0, None):
            status = "failed"
        limits = self.config.get("limits") or {}
        artifacts_meta = []
        warnings = []
        run_dir = self.store.run_dir(run_id)
        io_dir = os.path.join(run_dir, "executions", "io")
        proc_meta = execution.get("process") or {}
        for kind, art_type in (("stdout", "log"), ("stderr", "log")):
            src = os.path.join(io_dir, "%s.%s" % (execution["execution_id"], kind))
            if os.path.isfile(src) and os.path.getsize(src) > 0:
                try:
                    meta, _dest, w = ART.collect(
                        self.store, run_id, execution["task_id"], execution["execution_id"],
                        src, art_type, source="agent" if kind == "stdout" else "agent",
                        trust="agent_generated", name="%s.log" % kind, limits=limits)
                    artifacts_meta.append(meta)
                    warnings.extend(w)
                except ValidationError as exc:
                    warnings.append(str(exc.message))
        result = RES.build_result(execution, parsed, output=output)
        result["artifacts"] = [
            {"artifact_id": m["artifact_id"], "type": m["type"], "path": m["path"]}
            for m in artifacts_meta]
        task = self.store.get_task(run_id, execution["task_id"])
        requires_review = status != "completed" or bool(result["errors"])
        result["requires_human_review"] = requires_review
        try:
            RES.validate_result_or_raise(result)
        except ValidationError as exc:
            result["status"] = "failed"
            result["errors"] = result["errors"] + ["result validation: %s" % exc.message]
            result["requires_human_review"] = True

        def mutate_execution(ex):
            ex["status"] = status if status in V.TERMINAL_EXECUTION_STATES or status == "blocked" else "failed"
            ex["end_time"] = S.now_iso()
            ex["exit_code"] = exit_code
            ex["result_ref"] = "results/%s.json" % execution["execution_id"]
            ex["artifacts"] = [{"artifact_id": m["artifact_id"], "type": m["type"],
                                "path": m["path"]} for m in artifacts_meta]
            ex["warnings"] = list(ex.get("warnings") or []) + warnings
            if status != "completed":
                ex["failure_class"] = adapters.get_adapter(execution["agent_id"]).classify_error(
                    exit_code or 1, output.get("stderr", ""))
            if parsed.get("effective_model"):
                ex["effective_model"] = parsed["effective_model"]
            if parsed.get("effective_effort"):
                ex["effective_effort"] = parsed["effective_effort"]
        final_status = "completed" if status == "completed" else (
            "failed" if status == "failed" else "failed")
        self.store.update_execution(run_id, execution["execution_id"], mutate_execution,
                                    event_type=None if final_status == "completed"
                                    else EVENTS["execution_failed"],
                                    event_payload={"failure_class":
                                                   "unknown" if final_status == "completed" else None})
        self.store.save_result(run_id, execution["execution_id"], result)
        for meta in artifacts_meta:
            self.store.record_event(run_id, EVENTS["artifact_collected"],
                                    task_id=execution["task_id"],
                                    execution_id=execution["execution_id"],
                                    payload={"artifact_id": meta["artifact_id"],
                                             "path": meta["path"]})
        task_status = "completed" if final_status == "completed" else "failed"

        def mutate_task(t):
            t["status"] = task_status
            if final_status != "completed":
                t["failure_class"] = adapters.get_adapter(execution["agent_id"]).classify_error(
                    exit_code or 1, output.get("stderr", ""))
            if task_status == "completed":
                profiles_requiring = ((self.config.get("verification") or {})
                                      .get("default_profiles") or [])
                if (self.config.get("verification") or {}).get("require_independent", True) \
                        and task.get("profile") in profiles_requiring:
                    t["verification_status"] = "pending"
        self.store.update_task(run_id, execution["task_id"], mutate_task, force=True)
        if task.get("mode") == "redundant":
            self._check_redundant_completion(run_id, task)

    def _check_redundant_completion(self, run_id, task):
        """Expose disagreement between redundant executions for adjudication.

        The comparison is persisted with the task so adjudication has durable
        evidence; a disagreement marks the task adjudication_required and
        blocks integration until a decision is recorded.
        """
        executions = [self.store.get_execution(run_id, eid)
                      for eid in task.get("execution_ids", [])]
        if not executions or any(ex["status"] in ACTIVE_EXECUTION_STATES for ex in executions):
            return
        results = [self.store.get_result(run_id, ex["execution_id"]) for ex in executions]
        results = [r for r in results if r]
        if len(results) >= 2:
            comparison = RES.compare_results(results)
            if comparison["disagreement"]:
                evidence = ADJ.compare_executions(executions)
                def mutate(t):
                    t["verification_status"] = "adjudication_required"
                    t["redundancy_comparison"] = evidence
                self.store.update_task(run_id, task["task_id"], mutate, force=True)
                self.store.record_event(run_id, "adjudication_required",
                                        task_id=task["task_id"],
                                        payload=comparison)

    def adjudicate(self, run_id, task_id, winner_execution_id, rationale,
                   decided_by="orchestrator (LLM evaluation)"):
        """Record a persisted adjudication decision (spec 10.5)."""
        return ADJ.record_decision(self.store, run_id, task_id,
                                   winner_execution_id, rationale,
                                   decided_by=decided_by)

    def _handle_timeout(self, run_id, execution):
        registry = runtimes.build_registry()
        runtime = registry[execution["runtime_id"]]
        self.store.record_event(run_id, EVENTS["execution_timed_out"],
                                task_id=execution["task_id"],
                                execution_id=execution["execution_id"],
                                payload={"timeout_seconds": execution.get("timeout_seconds")})
        cancel_result = self._canonical_cancellation(
            runtime.cancel(execution, self.config))
        updates = {
            "status": "timed_out",
            "failure_class": "timeout",
            "end_time": S.now_iso(),
            "cancellation": cancel_result,
        }
        self.store.update_execution(run_id, execution["execution_id"],
                                    lambda ex: ex.update(updates))
        self.store.update_task(run_id, execution["task_id"],
                               lambda t: t.update({"status": "failed",
                                                   "failure_class": "timeout"}),
                               force=True)

    # ---------------------------------------------------------------- cancel

    def _canonical_cancellation(self, outcome):
        """Clamp a runtime cancellation result to the canonical vocabulary
        (spec 16.2) and record whether the request was accepted."""
        if not isinstance(outcome, dict) or outcome.get("outcome") not in V.CANCELLATION_OUTCOMES:
            outcome = {"outcome": "unknown",
                       "reason": "runtime returned a non-canonical cancellation outcome",
                       "raw": outcome}
        outcome["requested"] = True
        outcome["accepted"] = outcome["outcome"] != "unknown"
        return outcome

    def cancel_execution(self, run_id, execution_id, reason=None):
        execution = self.store.get_execution(run_id, execution_id)
        if execution["status"] in V.TERMINAL_EXECUTION_STATES:
            raise ConflictError("execution %s is already terminal (%s)"
                                % (execution_id, execution["status"]))
        registry = runtimes.build_registry()
        runtime = registry[execution["runtime_id"]]
        self.store.record_event(run_id, EVENTS["cancellation_requested"],
                                task_id=execution["task_id"],
                                execution_id=execution_id,
                                payload={"reason": reason})
        outcome = self._canonical_cancellation(runtime.cancel(execution, self.config))
        if outcome["accepted"]:
            self.store.record_event(run_id, "cancellation_accepted",
                                    task_id=execution["task_id"],
                                    execution_id=execution_id,
                                    payload={"outcome": outcome["outcome"]})
        if outcome["outcome"] == "terminated":
            updates = {"status": "cancelled", "end_time": S.now_iso(),
                       "cancellation": outcome}
            self.store.update_execution(run_id, execution_id, lambda ex: ex.update(updates))
            task = self.store.get_task(run_id, execution["task_id"])
            if task["status"] == "running":
                self.store.update_task(run_id, task["task_id"],
                                       lambda t: t.update({"status": "ready"}), force=True)
        else:
            self.store.update_execution(
                run_id, execution_id,
                lambda ex: ex.update({"cancellation": outcome}))
        return outcome

    def cancel_run(self, run_id, reason=None):
        outcomes = {}
        manifest = self.store.get_manifest(run_id)
        if manifest["status"] in V.TERMINAL_RUN_STATES:
            return {"outcome": "already_terminal", "run_status": manifest["status"]}
        for execution in self.active_executions(run_id):
            outcomes[execution["execution_id"]] = self.cancel_execution(
                run_id, execution["execution_id"], reason)
        self.store.update_manifest(run_id, lambda m: m.update({"status": "cancelled"}))
        for task in self.store.list_tasks(run_id):
            if task["status"] in ("running", "ready", "pending", "blocked"):
                self.store.update_task(run_id, task["task_id"],
                                       lambda t: t.update({"status": "cancelled"}),
                                       force=True)
        return outcomes

    # ----------------------------------------------------------------- misc

    def run_summary(self, run_id):
        manifest = self.store.get_manifest(run_id)
        tasks = self.store.list_tasks(run_id)
        executions = self.store.list_executions(run_id)
        results = {}
        for ex in executions:
            r = self.store.get_result(run_id, ex["execution_id"])
            if r:
                results[ex["execution_id"]] = {
                    "status": r["status"], "summary": r.get("summary"),
                    "requires_human_review": r.get("requires_human_review"),
                }
        return {
            "run_id": run_id,
            "status": manifest["status"],
            "tasks": [{"task_id": t["task_id"], "status": t["status"],
                       "profile": t.get("profile"),
                       "verification_status": t.get("verification_status"),
                       "failure_class": t.get("failure_class")} for t in tasks],
            "executions": [{"execution_id": ex["execution_id"], "task_id": ex["task_id"],
                            "agent_id": ex["agent_id"], "runtime_id": ex["runtime_id"],
                            "status": ex["status"],
                            "requested_model": ex.get("requested_model"),
                            "effective_model": ex.get("effective_model"),
                            "requested_effort": ex.get("requested_effort"),
                            "effective_effort": ex.get("effective_effort"),
                            "exit_code": ex.get("exit_code"),
                            "failure_class": ex.get("failure_class")}
                           for ex in executions],
            "results": results,
        }


def _task_modifies_repo(task):
    """Whether the task is expected to write to the repository.

    Read-only tasks (research, review, investigation) may share a working
    directory; only repo-modifying work requires exclusive access or a
    worktree. Isolation preference alone does not imply writes.
    """
    profile = task.get("profile") or ""
    modifying_profiles = {"implementation", "bug_fix", "refactoring", "documentation",
                          "testing"}
    if task.get("modifies_repo") is not None:
        return bool(task["modifies_repo"])
    return profile in modifying_profiles
