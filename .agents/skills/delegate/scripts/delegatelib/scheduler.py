"""Dependency-aware orchestration engine (spec §10).

Deterministic responsibilities owned here: task graph validation, readiness,
scheduling under global and per-agent concurrency limits, duplicate-execution
prevention, execution creation, runtime invocation through the runtime layer,
timeout enforcement with graceful termination, failure classification,
dependency failure propagation, result collection and validation.

NOT owned here (LLM/Skill responsibilities): task decomposition, agent
preference, result evaluation beyond schema validation, adjudication decisions.
"""

import hashlib
import json
import os
import time

from . import artifacts as artifacts_lib
from . import events as events_lib
from . import prompt as prompt_lib
from . import results as results_lib
from . import worktree as worktree_lib
from .adapters import get_adapter
from .errors import AuthorizationError, ExecutionError, SecurityError, StateError
from .runtimes import RuntimeRegistry, select_runtime
from .runtimes.headless import HeadlessRuntime, process_is_alive, terminate_tree
from .runtimes.herdr import HerdrRuntime


def plan_hash(tasks):
    canonical = json.dumps(
        [
            {
                "task_id": t["task_id"],
                "dependencies": sorted(t.get("dependencies") or []),
                "profiles": sorted(t.get("profiles") or []),
                "roles": sorted(t.get("roles") or []),
                "eligible_agents": sorted(t.get("eligible_agents") or []),
                "isolation": t.get("isolation"),
                "redundancy": t.get("redundancy"),
            }
            for t in sorted(tasks, key=lambda x: x["task_id"])
        ],
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_graph(tasks):
    ids = {t["task_id"] for t in tasks}
    for task in tasks:
        for dep in task.get("dependencies") or []:
            if dep not in ids:
                raise StateError(f"task {task['task_id']} depends on unknown task {dep}")
    # Cycle detection (DFS, three colors)
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {tid: WHITE for tid in ids}
    dep_map = {t["task_id"]: t.get("dependencies") or [] for t in tasks}

    def visit(tid, path):
        if color[tid] == GRAY:
            cycle = " -> ".join(path + [tid])
            raise StateError(f"dependency cycle detected: {cycle}")
        if color[tid] == BLACK:
            return
        color[tid] = GRAY
        for dep in dep_map[tid]:
            visit(dep, path + [tid])
        color[tid] = BLACK

    for tid in ids:
        visit(tid, [])
    return True


def resolve_model_effort(config, task, agent_id, adapter):
    """Resolve (model, effort, reason) for a task+agent from config allowlists."""
    agent_cfg = ((config.get("agents") or {}).get("config") or {}).get(agent_id) or {}
    profiles = agent_cfg.get("task_profiles") or {}
    reasons = []
    model = None
    effort = None

    task_model = task.get("requested_model")
    task_effort = task.get("requested_effort")
    if task_model or task_effort:
        reasons.append("explicit task request")
    if not task_model and task.get("profiles"):
        for profile in task["profiles"]:
            if profile in profiles and (profiles[profile].get("model") or profiles[profile].get("effort")):
                task_model = task_model or profiles[profile].get("model")
                task_effort = task_effort or profiles[profile].get("effort")
                reasons.append(f"agent task-profile override for '{profile}'")
                break
    if not task_model and not task_effort:
        if agent_cfg.get("models"):
            first = agent_cfg["models"][0]
            model, effort = first.get("name"), (first.get("efforts") or [None])[0]
            reasons.append("first declared model/effort of flexible config")
        elif agent_cfg.get("model"):
            model, effort = agent_cfg.get("model"), agent_cfg.get("effort")
            reasons.append("agent fixed configuration")

    model = task_model or model
    effort = task_effort or effort

    if model and agent_cfg.get("models"):
        allowed = {m["name"]: m.get("efforts") or [] for m in agent_cfg["models"]}
        if model not in allowed:
            raise AuthorizationError(
                f"model {model!r} is not in the authorized model allowlist for agent '{agent_id}' "
                f"(declared: {sorted(allowed)})"
            )
        if effort and allowed[model] and effort not in allowed[model]:
            raise AuthorizationError(
                f"effort {effort!r} is not authorized for model {model!r} of agent '{agent_id}' "
                f"(declared: {allowed[model]}); refusing to substitute"
            )
    if effort is not None:
        adapter.effort_cli_value(effort)  # validates mapping; raises if unmappable
    reason = "; ".join(reasons) if reasons else "agent default"
    return model, effort, reason


def eligible_agents_for(config, task, installed_ids, authenticated_ids=None):
    """Intersect: explicit task eligibility, authorization allowlist, installation.

    Authorization is separate from installation (spec §7.1-7.3): an agent must
    be authorized AND installed; authentication is reported, and only blocks
    execution when the adapter can prove non-authentication.
    """
    security_allow = (config.get("agents") or {}).get("allow") or []
    authorized = set(security_allow) if security_allow else None
    eligible = set(task.get("eligible_agents") or []) or None
    known = set(installed_ids)
    candidates = []
    for agent_id in sorted(known):
        if agent_id == "mock" and "mock" not in security_allow:
            continue  # the mock agent is a test double: explicit authorization required
        if authorized is not None and agent_id not in authorized:
            continue
        if eligible is not None and agent_id not in eligible:
            continue
        if authenticated_ids is not None and agent_id not in authenticated_ids:
            continue
        candidates.append(agent_id)
    return candidates


class RunEngine:
    def __init__(self, store, config, run_id, log=None):
        self.store = store
        self.config = config
        self.run_id = run_id
        self.run_dir = store.require_run_dir(run_id)
        self.log = log or (lambda message: None)
        self.handles = {}          # execution_id -> headless ProcessHandle
        self.execution_started = {}  # execution_id -> monotonic start
        self.task_timeouts = {}

    # ------------------------------------------------------------- helpers
    def _tasks(self):
        return self.store.list_tasks(self.run_id)

    def _resources(self):
        return self.config.get("resources") or {}

    def _execution_cfg(self):
        return self.config.get("execution") or {}

    def _installed_ids(self):
        from .adapters import all_adapter_ids

        installed = []
        for agent_id in all_adapter_ids():
            adapter = get_adapter(agent_id)
            if adapter and adapter.probe().get("installed"):
                installed.append(agent_id)
        return installed

    def _check_plan_approval(self, tasks):
        rpa = (self.config.get("delegation") or {}).get("require_plan_approval", "auto")
        if rpa is False or rpa == "auto":
            return
        ph = plan_hash(tasks)
        approval = self.store.has_approval(self.run_id, "plan", plan_hash=ph)
        if not approval:
            raise AuthorizationError(
                "plan approval is required (delegation.require_plan_approval=true) but no "
                f"matching approval for plan hash {ph[:12]}... exists; run 'delegate plan' "
                "then 'delegate approve' with that hash"
            )

    # -------------------------------------------------------------- launch
    def _launch_task(self, task, mode):
        task_id = task["task_id"]
        installed = self._installed_ids()
        candidates = eligible_agents_for(self.config, task, installed)
        if not candidates:
            self.store.update_task(
                self.run_id, task_id, status="blocked",
                fields={"blocked_reason": "no eligible agent (authorized ∩ installed ∩ eligible)"},
            )
            self.log(f"[block] {task_id}: no eligible agent")
            return []

        wanted = 1
        redundancy = task.get("redundancy") or {}
        if mode == "redundant" or redundancy.get("count"):
            wanted = int(redundancy.get("count") or 2)

        group_id = f"rg-{task_id}" if wanted > 1 else None
        launches = []
        agent_pool = list(candidates)
        for index in range(wanted):
            if redundancy.get("distinct_agents", True) and len(agent_pool) >= wanted:
                agent_id = agent_pool[index]  # one distinct agent per execution
            else:
                # Fewer eligible agents than wanted executions: multiple
                # concurrent instances of the same agent are supported
                # (spec §7.6) — one agent id, independent executions.
                agent_id = agent_pool[index % len(agent_pool)]
            launches.append((agent_id, group_id))
        return launches

    def _spawn_execution(self, task, agent_id, group_id=None, attempt=None):
        run_id = self.run_id
        task_id = task["task_id"]
        adapter = get_adapter(agent_id)
        capability = adapter.capability()

        # Runtime selection (strict; no silent fallback)
        requested_runtime = (
            self.store.get_manifest(run_id).get("requested_runtime")
            or self.config.get("runtime")
            or "auto"
        )
        runtime_id, runtime_reason = select_runtime(self.config, requested_runtime, capability)
        if runtime_id == "herdr":
            raise ExecutionError(
                "herdr execution is not schedulable in this build: the HerdrRuntime pane "
                "lifecycle is live-validated (see runtimes/herdr/runtime.md and "
                "tests/test_live_herdr.py) but the engine's handle machinery is "
                "headless-coupled, so the scheduler refuses instead of half-driving herdr. "
                "Strict selection never falls back to headless."
            )
        runtime = RuntimeRegistry.get(runtime_id)()

        model, effort, selection_reason = resolve_model_effort(self.config, task, agent_id, adapter)

        # Isolation
        isolation = task.get("isolation")
        modifies = task.get("modifies_repo")
        if isolation is None:
            isolation = (self._execution_cfg().get("isolation") or "shared") if modifies else "shared"
        worktree_record = None
        cwd = self.store.repo_root
        if isolation == "worktree":
            if modifies is False:
                isolation = "shared"
            else:
                worktree_record = worktree_lib.create_worktree(
                    self.store, self.config, run_id, task_id, None, self.store.repo_root
                )
                cwd = worktree_record["path"]

        prompt = self._compose_prompt(task)
        attempt = attempt or (1 + max(
            [e.get("attempt", 0) for e in self.store.list_executions(run_id, task_id)] or [0]
        ))
        # Last-point guard: refuse to create an execution record inside a run
        # that was externally cancelled while we were preparing the spawn.
        manifest_status = self.store.get_manifest(run_id)["status"]
        if manifest_status in ("cancelled", "abandoned"):
            raise ExecutionError(
                f"run {run_id} is {manifest_status}; refusing to spawn execution for task {task_id}"
            )
        execution = self.store.create_execution(run_id, task_id, fields={
            "agent": agent_id,
            "runtime": runtime_id,
            "role": (task.get("roles") or [None])[0],
            "profile": (task.get("profiles") or [None])[0],
            "requested_model": model,
            "requested_effort": effort,
            "adapter_version": capability.get("adapter_version"),
            "cli_version": capability.get("cli_version"),
            "selection_reason": f"{selection_reason}; runtime: {runtime_reason}",
            "attempt": attempt,
            "redundant_group": group_id,
            "recovery": {"resumed": False} if attempt > 1 else None,
        })
        execution_id = execution["execution_id"]

        prompt_path = os.path.join(self.run_dir, "executions", f"{execution_id}.prompt.md")
        os.makedirs(os.path.dirname(prompt_path), exist_ok=True)
        from .atomicio import write_text_atomic

        write_text_atomic(prompt_path, prompt)

        self.store.update_execution(run_id, execution_id, fields={"prompt_file": os.path.relpath(prompt_path, self.run_dir), "worktree": worktree_record})
        self.store.update_execution(run_id, execution_id, status="starting")

        log_dir = os.path.join(self.run_dir, "artifacts", task_id, execution_id)
        handle, process_meta = runtime.start(
            adapter=adapter,
            prompt=prompt,
            model=model,
            effort=effort,
            cwd=cwd,
            env_policy=self.config.get("security") or {},
            log_dir=log_dir,
        )
        handle.execution_id = execution_id
        self.handles[execution_id] = handle
        self.execution_started[execution_id] = time.monotonic()

        self.store.update_execution(run_id, execution_id, fields={
            "process": process_meta,
            "logs": {"stdout": os.path.join(log_dir, "stdout.log"), "stderr": os.path.join(log_dir, "stderr.log")},
        }, status="running", event="process_started", event_payload={"pid": process_meta["pid"], "cwd": process_meta["cwd"]})

        task_now = self.store.get_task(run_id, task_id)
        assigned = task_now.get("assigned_executions") or []
        assigned.append(execution_id)
        if task_now["status"] != "running":
            self.store.update_task(run_id, task_id, fields={"assigned_executions": assigned}, status="running")
        else:
            self.store.update_task(run_id, task_id, fields={"assigned_executions": assigned})
        self.log(f"[start] {task_id} exec={execution_id} agent={agent_id} runtime={runtime_id} pid={process_meta['pid']}")
        return execution

    def _compose_prompt(self, task):
        skill_dir = _skill_dir()
        role_text, role_prov = prompt_lib.load_role_or_profile(
            "role", (task.get("roles") or [None])[0], self.store.repo_root, skill_dir
        )
        profile_text, profile_prov = prompt_lib.load_role_or_profile(
            "profile", (task.get("profiles") or [None])[0], self.store.repo_root, skill_dir
        )
        if role_prov == "repository" and (self.config.get("security") or {}).get("repository_instructions") == "require_trust":
            # Repository-level definitions are untrusted until reviewed; the
            # orchestrator is instructed (SKILL.md) to review them before
            # launching. Here they are fenced like other untrusted content.
            role_text = prompt_lib.fence_untrusted(f"[repository-defined role — unverified]\n{role_text}")
        context_parts = [f"Task: {task.get('title')}\n\n{task.get('description', '')}"]
        if task.get("objective"):
            context_parts.append(f"Objective: {task['objective']}")
        if task.get("acceptance_criteria"):
            context_parts.append("Acceptance criteria:\n" + "\n".join(f"- {c}" for c in task["acceptance_criteria"]))
        for dep in task.get("dependencies") or []:
            dep_task = self.store.get_task(self.run_id, dep)
            for execution in self.store.list_executions(self.run_id, dep):
                if execution.get("result") and execution["result"].get("status") == "completed":
                    context_parts.append(
                        "Context from completed dependency "
                        f"'{dep}':\n{prompt_lib.transfer_context(execution['result'], self._resources().get('max_context_transfer_chars'))}"
                    )
        constraints = []
        if task.get("expected_artifacts"):
            constraints.append("Produce the following artifact kinds: " + ", ".join(task["expected_artifacts"]))
        constraints.append("Do not touch files outside your working directory.")
        return prompt_lib.compose_prompt(
            base_instructions=prompt_lib.BASE_INSTRUCTIONS,
            role_text=role_text,
            profile_text=profile_text,
            task_context="\n\n".join(context_parts),
            constraints=constraints,
            context_source=f"task {task['task_id']} of run {self.run_id}",
            max_context_chars=self._resources().get("max_context_transfer_chars"),
        )

    # --------------------------------------------------------------- poll
    def _poll_one(self, execution_id):
        run_id = self.run_id
        execution = self.store.get_execution(run_id, execution_id)
        handle = self.handles.get(execution_id)
        task = self.store.get_task(run_id, execution["task_id"])
        timeout = task.get("timeout_seconds") or self._execution_cfg().get("timeout_seconds") or 1800
        grace = self._execution_cfg().get("termination_grace_seconds", 10)

        exit_code = handle.popen.poll() if handle else None
        if exit_code is None:
            elapsed = time.monotonic() - self.execution_started[execution_id]
            if elapsed > timeout:
                events_lib.append_event(
                    self.run_dir, run_id, "execution_timed_out",
                    {"elapsed_seconds": round(elapsed, 1), "timeout_seconds": timeout},
                    task_id=task["task_id"], execution_id=execution_id,
                )
                outcome = terminate_tree(handle.popen.pid, grace)
                stdout, stderr = handle.runtime_collect() if hasattr(handle, "runtime_collect") else _collect(handle)
                self._finalize_execution(execution, task, exit_code=None, timed_out=True,
                                         stdout=stdout, stderr=stderr, termination=outcome)
            return False

        stdout, stderr = _collect(handle)
        self._finalize_execution(execution, task, exit_code=exit_code, timed_out=False,
                                 stdout=stdout, stderr=stderr, termination=None)
        return True

    def _finalize_execution(self, execution, task, exit_code, timed_out, stdout, stderr, termination):
        run_id = self.run_id
        execution_id = execution["execution_id"]
        task_id = task["task_id"]
        adapter = get_adapter(execution["agent"])
        execution = self.store.get_execution(run_id, execution_id)  # fresh (cancellation may have raced)

        cancelled_by_request = bool((execution.get("cancellation") or {}).get("requested")) and not timed_out
        if cancelled_by_request:
            status = "cancelled"
            parsed = {"status": "failed", "summary": "terminated by cancellation request"}
        elif timed_out:
            status = "timed_out"
            parsed = {"status": "failed", "summary": "execution terminated after timeout"}
        else:
            parsed = adapter.parse_output(stdout, stderr, exit_code)
            status = {"completed": "completed", "failed": "failed", "blocked": "blocked"}.get(
                parsed.get("status"), "failed" if exit_code != 0 else "completed"
            )

        fields = {}
        if parsed.get("model_observed"):
            fields["effective_model"] = parsed["model_observed"]
        if parsed.get("effort_observed"):
            fields["effective_effort"] = parsed["effort_observed"]
        if termination:
            fields["cancellation"] = termination

        failure_class = None
        if status in ("failed", "timed_out"):
            failure_class = "timeout" if timed_out else adapter.classify_error(exit_code or 1, stderr, stdout=stdout)
            fields["errors"] = [{"class": failure_class, "exit_code": exit_code, "detail": (stderr or "")[:1000]}]

        if status == "cancelled":
            # The execution record already carries the staged cancellation;
            # only mark the terminal state here (engine observed the death).
            if execution["status"] != "cancelled":
                self.store.update_execution(run_id, execution_id, status="cancelled",
                                            event="cancellation_outcome",
                                            event_payload={"outcome": "terminated", "observed_by": "engine"})
            task_now = self.store.get_task(run_id, task_id)
            if task_now["status"] not in ("cancelled", "completed", "failed"):
                self.store.update_task(run_id, task_id, status="cancelled",
                                       fields={"blocked_reason": "cancelled"})
            self.log(f"[cancel] {task_id} exec={execution_id} cancelled")
            return

        self.store.update_execution(
            run_id, execution_id,
            fields=fields,
            status=status,
            event="execution_failed" if status in ("failed", "timed_out") else None,
            event_payload={"exit_code": exit_code, "failure_class": failure_class},
        )

        # Preserve execution logs as artifacts
        if execution.get("logs", {}).get("stderr"):
            artifacts_lib.collect_artifact(
                self.store, self.config, run_id, task_id, execution_id,
                artifact_type="log", content=stderr or "(empty)", name="stderr.log",
            )

        # Result contract
        updated_exec, validation_errors = results_lib.record_result(self.store, {**execution, **fields}, parsed, self.config)

        # Worktree diff collection for modifying executions
        worktree_record = updated_exec.get("worktree")
        if worktree_record and worktree_record.get("path"):
            try:
                worktree_lib.collect_diff(self.store, self.config, run_id, task_id, execution_id, worktree_record)
                self.store.update_execution(run_id, execution_id, fields={"worktree": worktree_record})
            except Exception as exc:  # diff collection must never lose the result
                events_lib.append_event(self.run_dir, run_id, "warning",
                                        {"message": f"diff collection failed: {exc}"}, task_id=task_id)

        # Task outcome (guarded: redundant tasks may finalize multiple times)
        task_now = self.store.get_task(run_id, task_id)
        if task_now["status"] in ("completed", "failed", "cancelled"):
            return  # already decided by an earlier execution of this task
        if status == "completed" and not validation_errors:
            self.store.update_task(run_id, task_id, status="completed", fields={
                "failure": None,
            })
            self.log(f"[done] {task_id} exec={execution_id} completed")
        elif status == "blocked":
            self.store.update_task(run_id, task_id, status="blocked",
                                   fields={"blocked_reason": "agent reported blocked state"})
            self.log(f"[block] {task_id} exec={execution_id} blocked")
        else:
            self.store.update_task(run_id, task_id, status="failed", fields={
                "failure": {
                    "class": failure_class or "result_validation_failure",
                    "execution_id": execution_id,
                    "exit_code": exit_code,
                    "result_validation_errors": validation_errors[:5],
                }
            })
            self.log(f"[fail] {task_id} exec={execution_id} {status} ({failure_class})")

    # ---------------------------------------------------------- main loop
    def execute(self, mode_override=None, max_parallel=None, poll_interval=0.25):
        run_id = self.run_id
        tasks = self._tasks()
        validate_graph(tasks)
        self._check_plan_approval(tasks)

        manifest = self.store.get_manifest(run_id)
        if manifest["status"] in ("created",):
            self.store.set_run_status(run_id, "running")
        elif manifest["status"] == "awaiting_approval":
            self.store.set_run_status(run_id, "running")

        max_parallel = max_parallel or self._execution_cfg().get("max_parallel") or 3
        per_agent_limits = self._execution_cfg().get("per_agent_concurrency") or {}
        run_timeout = self._resources().get("run_timeout_seconds") or 0
        started = time.monotonic()
        default_mode = mode_override or manifest.get("mode") or (self.config.get("delegation") or {}).get("default_mode") or "auto"

        failure_seen = False
        previous_snapshot = None
        while True:
            # Honor an external run-level cancellation (e.g. 'delegate cancel'
            # racing engine startup, before any execution record exists): a
            # cancelled/abandoned run is terminal — stop launching instead of
            # running to completion behind the user's back.
            manifest_status = self.store.get_manifest(run_id)["status"]
            if manifest_status in ("cancelled", "abandoned"):
                self.log(f"[cancel] run externally {manifest_status}; stopping and cancelling remaining work")
                self.cancel_all(reason=f"run {manifest_status} externally")
                self._cancel_unlaunched_tasks()
                break
            tasks = self._tasks()
            state_map = {t["task_id"]: t for t in tasks}

            # Readiness transitions + dependency failure/blockage propagation
            for task in tasks:
                tid = task["task_id"]
                deps = task.get("dependencies") or []
                dep_states = [state_map[d]["status"] for d in deps if d in state_map]
                if task["status"] == "pending" and not deps:
                    self.store.update_task(run_id, tid, status="ready")
                elif task["status"] == "pending" and dep_states and all(s == "completed" for s in dep_states):
                    self.store.update_task(run_id, tid, status="ready")
                    self.log(f"[ready] {tid} (dependencies satisfied)")
                elif task["status"] in ("pending", "ready") and any(s in ("failed", "cancelled") for s in dep_states):
                    failed_deps = [d for d, s in zip(deps, dep_states) if s in ("failed", "cancelled")]
                    self.store.update_task(
                        run_id, tid, status="blocked",
                        fields={"blocked_reason": f"dependency failure: {failed_deps}"}
                    )
                    self.log(f"[block] {tid} (dependency failure: {failed_deps})")
                elif task["status"] in ("pending", "ready") and any(s == "blocked" for s in dep_states):
                    blocked_deps = [d for d, s in zip(deps, dep_states) if s == "blocked"]
                    self.store.update_task(
                        run_id, tid, status="blocked",
                        fields={"blocked_reason": f"dependency blocked: {blocked_deps}"}
                    )
                    self.log(f"[block] {tid} (dependency blocked: {blocked_deps})")

            # Refetch: readiness transitions above changed statuses
            tasks = self._tasks()

            # Launch ready tasks
            active = [eid for eid, h in self.handles.items() if h.popen.poll() is None]
            active_agents = {}
            for eid in active:
                try:
                    agent = self.store.get_execution(run_id, eid)["agent"]
                    active_agents[agent] = active_agents.get(agent, 0) + 1
                except Exception:
                    pass
            for task in tasks:
                if len(active) >= max_parallel:
                    break
                if task["status"] != "ready":
                    continue
                if self.store.get_manifest(run_id)["status"] in ("cancelled", "abandoned"):
                    break  # external cancellation while tasks were launching
                if any(e["status"] not in ("failed", "cancelled", "timed_out")
                       for e in self.store.list_executions(run_id, task["task_id"])):
                    continue  # duplicate prevention: an attempt already exists/is active
                mode = task.get("delegation_mode") or default_mode
                if mode == "parallel":
                    mode = "single"
                if mode == "auto":
                    mode = "redundant" if (task.get("redundancy") or {}).get("count") else "single"
                launches = self._launch_task(task, mode)
                for agent_id, group_id in launches:
                    limit = per_agent_limits.get(agent_id)
                    if limit is not None and active_agents.get(agent_id, 0) >= limit:
                        self.log(f"[wait] {task['task_id']} per-agent concurrency limit reached for {agent_id}")
                        continue
                    if len([eid for eid, h in self.handles.items() if h.popen.poll() is None]) >= max_parallel:
                        break
                    # Narrow the launch race: refuse to spawn into a run that
                    # was cancelled between the loop-top check and here.
                    if self.store.get_manifest(run_id)["status"] in ("cancelled", "abandoned"):
                        self.log("[cancel] run became terminal during launch; aborting spawn")
                        break
                    try:
                        execution = self._spawn_execution(task, agent_id, group_id)
                    except ExecutionError as exc:
                        # _spawn_execution's last-point guard refuses to spawn
                        # into an externally-cancelled run; stop gracefully.
                        if self.store.get_manifest(run_id)["status"] in ("cancelled", "abandoned"):
                            self.log(f"[cancel] {exc}")
                            break
                        raise
                    active.append(execution["execution_id"])
                    active_agents[agent_id] = active_agents.get(agent_id, 0) + 1

            # Poll running executions
            for execution_id in list(self.handles.keys()):
                handle = self.handles[execution_id]
                if handle.popen.poll() is None:
                    self._poll_one(execution_id)
                else:
                    if self.store.get_execution(run_id, execution_id)["status"] == "running":
                        self._poll_one(execution_id)

            # Run-level timeout
            if run_timeout and (time.monotonic() - started) > run_timeout:
                self.log("[run-timeout] run time budget exhausted; cancelling active executions")
                self.cancel_all(reason="run timeout budget exhausted")
                break

            # Termination conditions
            tasks = self._tasks()
            statuses = {t["status"] for t in tasks}
            active = [eid for eid, h in self.handles.items() if h.popen.poll() is None]
            if not active and statuses <= {"completed", "failed", "cancelled", "blocked"}:
                if "failed" in statuses or "cancelled" in statuses:
                    failure_seen = True
                break
            if not active:
                # No active work: only continue looping while readiness
                # transitions change something; otherwise we would spin forever.
                snapshot = json.dumps({t["task_id"]: t["status"] for t in tasks}, sort_keys=True)
                if snapshot == previous_snapshot:
                    stuck = [t["task_id"] for t in tasks if t["status"] in ("pending", "ready")]
                    if stuck:
                        self.log(f"[stall] no active executions and no schedulable progress; stuck tasks: {stuck}")
                    break
                previous_snapshot = snapshot
            time.sleep(poll_interval)

        tasks = self._tasks()
        statuses = [t["status"] for t in tasks]
        summary = {
            "tasks_total": len(tasks),
            "completed": statuses.count("completed"),
            "failed": statuses.count("failed"),
            "blocked": statuses.count("blocked"),
            "cancelled": statuses.count("cancelled"),
        }
        if all(s == "completed" for s in statuses) and statuses:
            final = "completed"
        elif any(s == "completed" for s in statuses) and not any(s == "running" for s in statuses):
            final = "failed" if any(s in ("failed", "blocked") for s in statuses) else "completed"
        elif failure_seen or any(s in ("failed", "blocked", "cancelled") for s in statuses):
            final = "failed"
        else:
            final = "failed"
        # An externally-cancelled run is terminal; never overwrite it with a
        # computed final status (transition would be invalid anyway).
        if self.store.get_manifest(run_id)["status"] not in ("completed", "failed", "cancelled", "abandoned"):
            try:
                self.store.set_run_status(run_id, final, summary=summary)
            except Exception:
                pass
        return summary

    # --------------------------------------------------------- cancellation
    def cancel_all(self, reason="cancelled by user"):
        run_id = self.run_id
        for execution_id, handle in list(self.handles.items()):
            if handle.popen.poll() is None:
                events_lib.append_event(self.run_dir, run_id, "cancellation_requested",
                                        {"reason": reason}, execution_id=execution_id)
                outcome = terminate_tree(handle.popen.pid, self._execution_cfg().get("termination_grace_seconds", 10))
                events_lib.append_event(self.run_dir, run_id, "cancellation_outcome",
                                        outcome, execution_id=execution_id)
                execution = self.store.get_execution(run_id, execution_id)
                if execution["status"] == "running":
                    self.store.update_execution(run_id, execution_id, status="cancelled",
                                                fields={"cancellation": {**outcome, "requested": True, "reason": reason}})
                    self.store.update_task(run_id, execution["task_id"], status="cancelled",
                                           fields={"blocked_reason": reason})

    def _cancel_unlaunched_tasks(self):
        """Cancel tasks that never launched (external run-level cancellation
        before spawn). Never touches tasks with a live execution — those are
        cancel_all()'s job."""
        for task in self._tasks():
            if task["status"] in ("pending", "ready", "blocked"):
                self.store.update_task(self.run_id, task["task_id"], status="cancelled",
                                       fields={"blocked_reason": "run cancelled externally"})


def _collect(handle):
    from .runtimes.headless import HeadlessRuntime

    runtime = HeadlessRuntime()
    return runtime.collect(handle)


def _skill_dir():
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
