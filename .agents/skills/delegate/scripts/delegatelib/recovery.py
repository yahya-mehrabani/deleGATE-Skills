"""Recovery and reconciliation (spec §11.8-11.9).

Core rules:
  - A timeout or communication failure is NOT proof a prompt was never
    submitted; ambiguous executions are never retried automatically.
  - Process identity is validated beyond the PID (start time, cmdline, cwd)
    before any claim about aliveness.
  - Recovery first reports; only explicit user-authorized actions change state.
"""

import os

from . import events as events_lib
from .errors import StateError
from .runtimes.headless import process_is_alive


def reconcile(store, run_id, log=None):
    """Inspect all non-terminal executions and classify them.

    Returns an assessment dict; mutates only execution state where evidence
    is unambiguous (process dead + no result -> blocked with reason).
    """
    log = log or (lambda message: None)
    run_dir = store.require_run_dir(run_id)
    assessment = {"executions": [], "ambiguous": [], "can_continue": [], "actions": []}

    for execution in store.list_executions(run_id):
        if execution.get("status") in ("completed", "failed", "timed_out", "cancelled"):
            continue
        process = execution.get("process") or {}
        pid = process.get("pid")
        entry = {
            "execution_id": execution["execution_id"],
            "task_id": execution["task_id"],
            "status": execution["status"],
            "pid": pid,
        }
        if execution.get("status") in ("created", "starting") and not pid:
            entry["classification"] = "never_started"
            entry["action"] = "restart (safe: no process was launched)"
            assessment["executions"].append(entry)
            assessment["can_continue"].append(entry)
            continue
        if pid:
            alive, reason = process_is_alive(
                pid,
                expected_start=process.get("start_time_probe"),
                cmdline_hint=(process.get("cmdline_redacted") or "").split(" ")[0] or None,
                cwd_hint=process.get("cwd"),
            )
            entry["process_alive"] = alive
            entry["identity_check"] = reason
            if alive:
                entry["classification"] = "still_running"
                entry["action"] = "wait or cancel (do not duplicate)"
                assessment["executions"].append(entry)
                assessment["can_continue"].append(entry)
                continue
        if execution.get("result"):
            entry["classification"] = "finished_unrecorded"
            entry["action"] = "collect result"
            assessment["executions"].append(entry)
            assessment["can_continue"].append(entry)
            continue
        # Dead process, no result: ambiguous. NOT retried automatically.
        entry["classification"] = "ambiguous"
        entry["action"] = "requires explicit decision: restart (new execution id) or cancel"
        assessment["executions"].append(entry)
        assessment["ambiguous"].append(entry)
        if execution["status"] != "blocked":
            store.update_execution(
                run_id, execution["execution_id"], status="blocked",
                fields={"recovery": {"assessed_at": events_lib.now_iso(),
                                     "reason": f"process dead without recorded result: {reason if pid else 'never started'}"}},
            )
            log(f"[recover] {execution['execution_id']}: ambiguous -> blocked")

    for execution in assessment["ambiguous"]:
        task_id = execution["task_id"]
        task = store.get_task(run_id, task_id)
        if task["status"] in ("pending", "ready", "running"):
            # Block only when no execution of this task can still continue
            remaining = store.list_executions(run_id, task_id)
            live = [e for e in remaining if e["status"] not in ("completed", "failed", "timed_out", "cancelled", "blocked")]
            if not live:
                store.update_task(run_id, task_id, status="blocked",
                                  fields={"blocked_reason": "execution ambiguous after recovery reconciliation"})
    events_lib.append_event(run_dir, run_id, "recovery_performed",
                            {"ambiguous": len(assessment["ambiguous"]),
                             "can_continue": len(assessment["can_continue"])})
    return assessment


def restart_execution(store, config, run_id, task_id, agent_id=None, engine=None):
    """Selective restart: new attempt with a NEW execution id after reconciliation."""
    task = store.get_task(run_id, task_id)
    if task["status"] in ("running",):
        raise StateError(
            f"task {task_id} is still running; reconcile (delegate resume) and cancel/confirm "
            "before restarting — automatic duplication is never performed"
        )
    from .scheduler import RunEngine

    engine = engine or RunEngine(store, config, run_id)
    executions = store.list_executions(run_id, task_id)
    attempt = 1 + max([e.get("attempt", 0) for e in executions] or [0])
    agent = agent_id or task.get("eligible_agents") or []
    candidate = agent[0] if agent else None
    if candidate is None:
        installed = engine._installed_ids()
        candidates = [
            a for a in eligible_agents(config, task, installed)
        ]
        if not candidates:
            raise StateError(f"no eligible agent available to restart task {task_id}")
        candidate = candidates[0]
    task_update_status = "ready"
    store.update_task(run_id, task_id, status=task_update_status, fields={"blocked_reason": None})
    return engine._spawn_execution(store.get_task(run_id, task_id), candidate,
                                   group_id=None, attempt=attempt)


def eligible_agents(config, task, installed_ids):
    from .scheduler import eligible_agents_for

    return eligible_agents_for(config, task, installed_ids)
