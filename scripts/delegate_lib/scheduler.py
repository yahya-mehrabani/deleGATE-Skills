"""Dependency DAG management, scheduling, budget enforcement, plan preview, and reconciliation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .common import ACTIVE_EXEC, Refused, SCHEMA_VERSION, TERMINAL_EXEC, new_id, now_iso
from .runtimes.base import RuntimeContract, RuntimeSelector
from .storage import StorageBackend, transition_task_status


def has_cycle(tasks: dict[str, dict[str, Any]]) -> bool:
    state: dict[str, int] = {}

    def visit(tid: str) -> bool:
        st = state.get(tid, 0)
        if st == 1:
            return True
        if st == 2:
            return False
        state[tid] = 1
        for dep in tasks[tid].get("depends") or []:
            if dep in tasks and visit(dep):
                return True
        state[tid] = 2
        return False

    return any(visit(tid) for tid in tasks)


def deps_satisfied(tasks: dict[str, dict[str, Any]], task: dict[str, Any]) -> bool:
    return all(
        tasks[d]["status"] == "completed" and tasks[d]["verification"]["status"] == "accepted"
        for d in (task.get("depends") or [])
    )


def refresh_graph(store: StorageBackend, run_id: str) -> dict[str, dict[str, Any]]:
    tasks = store.all_tasks(run_id)
    changed = True
    while changed:
        changed = False
        for t in tasks.values():
            failed_deps = [
                d
                for d in (t.get("depends") or [])
                if tasks[d]["status"] in ("failed", "cancelled")
                or tasks[d]["verification"]["status"] == "rejected"
            ]
            dep_blocked = t["status"] == "blocked" and str(t.get("blocked_reason") or "").startswith("dependency_failed")
            if failed_deps and t["status"] in ("pending", "ready"):
                t["blocked_reason"] = f"dependency_failed: {','.join(failed_deps)}"
                transition_task_status(store, run_id, t, "blocked", reason=t["blocked_reason"])
                changed = True
            elif dep_blocked and not failed_deps:
                t.pop("blocked_reason", None)
                transition_task_status(store, run_id, t, "pending", reason="dependencies recovered")
                changed = True
            elif t["status"] == "pending" and deps_satisfied(tasks, t):
                transition_task_status(store, run_id, t, "ready", reason="all dependencies completed and accepted")
                changed = True
    return store.all_tasks(run_id)


def count_active_executions(store: StorageBackend, run_id: str, agent_id: str | None = None) -> int:
    execs = store.all_executions(run_id)
    return sum(
        1
        for e in execs.values()
        if e["status"] in ACTIVE_EXEC and (agent_id is None or e["agent_id"] == agent_id)
    )


def check_run_budgets(store: StorageBackend, run_id: str, cfg: dict[str, Any]) -> None:
    budgets = cfg.get("budgets") or {}
    execs = store.all_executions(run_id)
    max_execs = budgets.get("max_executions_per_run")
    if max_execs is not None and len(execs) >= int(max_execs):
        raise Refused(f"run budget reached: max_executions_per_run={max_execs}")

    state = store.load_state(run_id)
    max_dur = budgets.get("max_run_duration_seconds")
    if max_dur is not None and state.get("created_at"):
        try:
            elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(state["created_at"])).total_seconds()
            if elapsed > float(max_dur):
                raise Refused(f"run budget exceeded: elapsed {int(elapsed)}s > max_run_duration_seconds={max_dur}")
        except ValueError:
            pass

    max_cost = budgets.get("max_estimated_cost_usd")
    if max_cost is not None:
        observed_cost = sum(
            float((e.get("usage") or {}).get("total_cost_usd") or 0.0)
            for e in execs.values()
            if (e.get("usage") or {}).get("reported")
        )
        if observed_cost >= float(max_cost):
            raise Refused(f"run cost budget reached: observed ${observed_cost:.4f} >= ${float(max_cost):.4f}")


def reconcile_run(
    store: StorageBackend,
    run_id: str,
    runtimes: dict[str, RuntimeContract],
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    from .storage import transition_exec_status

    findings: list[dict[str, Any]] = []
    execs = store.all_executions(run_id)
    for e in execs.values():
        if e["status"] not in ACTIVE_EXEC:
            continue
        rt = runtimes.get(e["runtime"])
        if not rt:
            continue
        update = rt.reconcile_status(e, cfg)
        if not update.get("changed"):
            if update.get("warning"):
                e.setdefault("warnings", []).append(update["warning"])
                store.save_execution(run_id, e)
            continue

        if update.get("timeout_event"):
            store.emit_event(
                run_id, "timeout", e["task_id"], e["execution_id"], timeout_seconds=e.get("timeout_seconds")
            )
        if update.get("error"):
            e.setdefault("errors", []).append(update["error"])
        if update.get("warning"):
            e.setdefault("warnings", []).append(update["warning"])

        extra: dict[str, Any] = {}
        if "exit_code" in update:
            extra["exit_code"] = update["exit_code"]
        if "cancel" in update:
            extra["cancel"] = update["cancel"]
        transition_exec_status(store, run_id, e, update["status"], note=update.get("note"), **extra)
        findings.append(
            {
                "execution_id": e["execution_id"],
                "task_id": e["task_id"],
                "finding": update.get("finding", update["status"]),
                "status": update["status"],
            }
        )

    # Sync task statuses based on executions
    execs = store.all_executions(run_id)
    for t in store.all_tasks(run_id).values():
        if t["status"] != "running":
            continue
        mine = [execs[x] for x in t.get("executions", []) if x in execs]
        if any(m["status"] in ACTIVE_EXEC for m in mine):
            if any(m["status"] == "blocked" for m in mine) and not any(
                m["status"] in ("running", "submitted", "starting") for m in mine
            ):
                transition_task_status(store, run_id, t, "blocked", reason="execution blocked on input/permission")
            continue
        if any(m["status"] == "completed" for m in mine):
            transition_task_status(store, run_id, t, "completed", reason="execution completed (verification pending)")
        elif mine and all(m["status"] in TERMINAL_EXEC for m in mine):
            if any(m["status"] == "orphaned" for m in mine):
                # Never mark completed or auto-retry ambiguous orphaned executions
                continue
            final_st = "cancelled" if all(m["status"] == "cancelled" for m in mine) else "failed"
            transition_task_status(store, run_id, t, final_st, reason="all executions terminal without success")

    refresh_graph(store, run_id)
    return findings


def build_execution_plan(
    store: StorageBackend,
    run_id: str,
    cfg: dict[str, Any],
    adapters: dict[str, dict[str, Any]],
    runtimes: dict[str, RuntimeContract],
    *,
    mode_override: str | None = None,
    runtime_override: str | None = None,
) -> dict[str, Any]:
    """Build and persist a structured Plan Preview with risk classification and approval checks."""
    tasks = refresh_graph(store, run_id)
    if has_cycle(tasks):
        raise Refused("task graph contains a dependency cycle")

    mode = mode_override or cfg["delegation"]["default_mode"]
    req_rt = runtime_override or cfg["runtime"]
    max_p = int(cfg["execution"]["max_parallel"])
    max_auto_fanout = int(cfg["delegation"].get("max_auto_fanout", 3))
    req_app_policy = cfg["delegation"].get("require_plan_approval", "auto")

    planned_tasks: list[dict[str, Any]] = []
    approval_reasons: list[str] = []
    has_redundant = any(t.get("mode") == "redundant" for t in tasks.values()) or mode == "redundant"
    has_shared_write = any(t.get("access") == "write" and t.get("isolation") == "shared" for t in tasks.values())
    has_write = any(t.get("access") == "write" for t in tasks.values())

    for tid, t in tasks.items():
        candidate_agents = t.get("agents") or []
        rt_choice = req_rt
        if req_rt == "auto" and candidate_agents and candidate_agents[0] in adapters:
            try:
                rt, _ = RuntimeSelector.select(cfg, adapters[candidate_agents[0]], runtimes, requested_runtime="auto")
                rt_choice = rt.runtime_id
            except Refused:
                rt_choice = "unresolved"
        planned_tasks.append(
            {
                "task_id": tid,
                "role": t["role"],
                "profile": t["profile"],
                "mode": t["mode"],
                "depends": t["depends"],
                "eligible_agents": candidate_agents,
                "runtime": rt_choice,
                "isolation": t["isolation"],
                "access": t["access"],
                "expected_artifacts": t.get("expected_artifacts") or [],
                "verification_strategy": t.get("verification_strategy") or "independent_evidence_required",
                "status": t["status"],
            }
        )

    if len(tasks) > max_auto_fanout:
        approval_reasons.append(f"fan-out {len(tasks)} tasks exceeds max_auto_fanout={max_auto_fanout}")
    if has_redundant:
        approval_reasons.append("redundant execution mode requested")
    if has_shared_write:
        approval_reasons.append("write task configured with shared (non-worktree) isolation")
    if req_app_policy == "always":
        approval_reasons.append("delegation.require_plan_approval is set to 'always'")

    if has_shared_write or has_redundant or len(tasks) > max_auto_fanout:
        risk = "high"
    elif has_write or len(tasks) > 1:
        risk = "medium"
    else:
        risk = "low"

    if req_app_policy == "never" and risk != "high":
        requires_approval = False
        approval_reasons = []
    else:
        requires_approval = bool(approval_reasons) or (risk == "high")

    plan = {
        "schema_version": SCHEMA_VERSION,
        "plan_id": new_id("plan"),
        "run_id": run_id,
        "mode": mode,
        "runtime": req_rt,
        "max_parallel": max_p,
        "risk_level": risk,
        "requires_approval": requires_approval,
        "approval_reasons": approval_reasons,
        "tasks": planned_tasks,
        "estimated_resources": {
            "task_count": len(tasks),
            "max_concurrent_slots": min(max_p, max(1, len(tasks))),
            "per_execution_timeout_seconds": cfg["execution"]["timeout_seconds"],
            "cost_estimate": "estimate_unavailable (provider pricing/token rates not locally observable)",
        },
        "created_at": now_iso(),
    }
    plan_path = store.save_plan(run_id, plan)
    store.emit_event(run_id, "plan_created", plan_id=plan["plan_id"], risk=risk, requires_approval=requires_approval)
    return {"plan": plan, "plan_file": str(plan_path)}


def next_schedulable_tasks(store: StorageBackend, run_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """Compute which tasks can be scheduled now without exceeding global or per-agent concurrency."""
    tasks = refresh_graph(store, run_id)
    max_p = int(cfg["execution"]["max_parallel"])
    active_global = count_active_executions(store, run_id)
    slots = max(0, max_p - active_global)
    per_agent_max = cfg["execution"].get("per_agent_max") or {}
    execs = store.all_executions(run_id)

    schedulable: list[dict[str, Any]] = []
    for tid, t in tasks.items():
        if t["status"] == "ready" or (
            t["mode"] == "redundant" and t["status"] in ("running", "completed") and t["verification"]["status"] == "pending"
        ):
            active_for_task = [e for e in execs.values() if e["task_id"] == tid and e["status"] in ACTIVE_EXEC]
            if active_for_task and t["mode"] != "redundant":
                continue
            schedulable.append(
                {
                    "task_id": tid,
                    "mode": t["mode"],
                    "eligible_agents": t.get("agents") or [],
                    "active_executions": len(active_for_task),
                }
            )

    active_by_agent: dict[str, int] = {}
    for e in execs.values():
        if e["status"] in ACTIVE_EXEC:
            active_by_agent[e["agent_id"]] = active_by_agent.get(e["agent_id"], 0) + 1

    return {
        "available_slots": slots,
        "active_global": active_global,
        "max_parallel": max_p,
        "active_by_agent": active_by_agent,
        "per_agent_max": per_agent_max,
        "schedulable_tasks": schedulable,
    }
