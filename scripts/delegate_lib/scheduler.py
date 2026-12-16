"""Deterministic, auditable scheduling: plan order, dependencies, limits, one scheduler per run."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from . import SCHEMA_VERSION, procs
from .store import ACTIVE_EXEC, Store
from .util import DelegateError, file_lock, new_id, now, write_json, read_json

ENTRY = Path(__file__).resolve().parents[1] / "delegate"
DEPENDENCY = "dependency failed"


def satisfied(task: dict) -> bool:
    return task["status"] == "completed" and task["verification"]["status"] == "accepted"


def dead(task: dict) -> bool:
    return (task["status"] in ("failed", "cancelled") or task["verification"]["status"] == "rejected"
            or (task["status"] == "blocked" and (task.get("blocked_reason") or "").startswith(DEPENDENCY)))


def orphans(execution: dict) -> list:
    """Processes still in the agent's process group after its supervisor is gone."""
    ident = execution.get("process") or {}
    if not ident.get("pgid") or ident.get("boot_id") != procs.boot_id():
        return []
    leader = procs.identity(ident["pid"])
    if leader["start_time"] is not None and leader["start_time"] != ident["start_time"]:
        return []  # the PID was reused: that group is not ours
    return procs.group_members(ident["pgid"])


def assess(execution: dict) -> str:
    """'alive', 'lost' or 'settled', from actual processes."""
    if execution["status"] not in ACTIVE_EXEC:
        return "settled"
    supervisor = execution.get("supervisor")
    if supervisor:
        return "alive" if procs.is_alive(supervisor) else "lost"
    import datetime
    age = datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(execution["created_at"])
    return "lost" if age.total_seconds() > 60 else "alive"


def reconcile(store: Store, run_id: str) -> list:
    changes = []
    for execution in store.executions(run_id):
        if assess(execution) != "lost":
            continue
        with store.lock(run_id):
            execution = store.execution(run_id, execution["execution_id"])
            if assess(execution) != "lost":
                continue
            left = orphans(execution)
            warnings = execution.get("warnings", [])
            if left:
                warnings = warnings + [f"Orphaned process(es) still running: {left}; `delegate cancel` stops them"]
            store.update_execution(run_id, execution["execution_id"], "lost", warnings=warnings,
                                   failure_category="ambiguous")
            task = store.task(run_id, execution["task_id"])
            if task["status"] == "running":
                store.move_task(task, "blocked", reason="ambiguous execution: the supervisor disappeared")
            store.event(run_id, "recovery_performed", task_id=execution["task_id"],
                        execution_id=execution["execution_id"], marked="lost", orphans=left)
            changes.append({"execution_id": execution["execution_id"], "marked": "lost", "orphans": left})
    return changes


def run_status(tasks: list, cancelled: bool) -> str:
    if cancelled:
        return "cancelled"
    if all(satisfied(t) for t in tasks):
        return "completed"
    awaiting = any(t["status"] == "completed" and t["verification"]["status"] not in ("accepted", "rejected")
                   for t in tasks)
    stuck = any(t["status"] == "blocked" and not dead(t) for t in tasks)
    if awaiting or stuck:
        return "waiting"
    if any(dead(t) for t in tasks):
        return "failed"
    return "waiting"


def active_everywhere(store: Store) -> list:
    return [e for run_id in store.list_runs() for e in store.executions(run_id) if assess(e) == "alive"]


def launch(store: Store, run_id: str, task: dict):
    """Create exactly one new attempt for a task and hand it to a detached supervisor."""
    with store.lock(run_id):
        for execution_id in task["executions"]:
            if store.execution(run_id, execution_id)["status"] in ACTIVE_EXEC + ("lost",):
                raise DelegateError("duplicate_execution", f"Task {task['task_id']} already has an open execution")
        spec = task["resolved"]
        execution_id = new_id("exec")
        record = {"schema_version": SCHEMA_VERSION, "execution_id": execution_id, "run_id": run_id,
                  "task_id": task["task_id"], "agent_id": spec["agent"], "runtime_id": spec["runtime"],
                  "role": spec["role"], "profile": spec["profile"], "status": "created",
                  "requested_model": spec["model"], "effective_model": None, "requested_effort": spec["effort"],
                  "effective_effort": None, "selection_reason": spec["selection_reason"],
                  "adapter_version": spec["adapter_version"], "cli_version": None, "permission": spec["permission"],
                  "isolation": spec["isolation"], "cancellation": {"state": "none", "reason": None},
                  "created_at": now(), "started_at": None, "ended_at": None, "artifacts": [], "errors": [],
                  "warnings": [], "result_ref": None, "exit_code": None, "cost_usd": None}
        store.save_execution(record)
        store.event(run_id, "execution_created", task_id=task["task_id"], execution_id=execution_id)
        task["executions"].append(execution_id)
        store.move_task(task, "running")
        log = open(store.run_dir(run_id) / "executions" / f"{execution_id}.supervisor.log", "w")
        child = subprocess.Popen([sys.executable, "-B", str(ENTRY), "_supervise", str(store.root), run_id,
                                  execution_id], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                 start_new_session=True)
        log.close()
        store.update_execution(run_id, execution_id, supervisor=procs.identity(child.pid))
        store.event(run_id, "task_scheduled", task_id=task["task_id"], execution_id=execution_id)
    return child, record


def scheduler_alive(store: Store, run_id: str) -> bool:
    path = store.run_dir(run_id) / "scheduler.json"
    return path.is_file() and procs.is_alive(read_json(path))


def schedule(store: Store, run_id: str) -> str:
    directory = store.run_dir(run_id)
    with file_lock(directory / "scheduler.lock", blocking=False):
        write_json(directory / "scheduler.json", procs.identity(os.getpid()))
        manifest = store.manifest(run_id)
        config = manifest["config"]
        store.set_run_status(run_id, "running")
        started, children, note = time.monotonic(), [], None
        while True:
            children = [c for c in children if c.poll() is None]
            reconcile(store, run_id)
            cancel = (directory / "cancel").exists()
            tasks = {t["task_id"]: t for t in store.tasks(run_id)}
            for task_id in manifest_order(store, run_id):
                task = tasks[task_id]
                bad = [d for d in task["depends_on"] if dead(tasks[d])]
                reason = task.get("blocked_reason") or ""
                if task["status"] in ("pending", "ready") and bad:
                    store.move_task(task, "blocked", reason=f"{DEPENDENCY}: {', '.join(bad)}")
                elif task["status"] == "blocked" and reason.startswith(DEPENDENCY) and not bad:
                    store.move_task(task, "ready")
                if cancel and task["status"] in ("pending", "ready", "blocked"):
                    store.move_task(task, "cancelled", reason="run cancelled")

            spent = [e["cost_usd"] for e in store.executions(run_id) if e.get("cost_usd") is not None]
            budget = config["execution"]
            if budget["run_budget_seconds"] and time.monotonic() - started > budget["run_budget_seconds"]:
                note = "run time budget exhausted; no further executions started"
            if budget["cost_budget_usd"] is not None and sum(spent) >= budget["cost_budget_usd"] and spent:
                note = "cost budget reached (counts only providers that report cost)"

            if not cancel and not note:
                with file_lock(store.root / ".launch.lock"):
                    active = active_everywhere(store)
                    for task_id in manifest_order(store, run_id):
                        task = store.task(run_id, task_id)
                        if task["status"] not in ("pending", "ready"):
                            continue
                        if not all(satisfied(tasks[d]) for d in task["depends_on"]):
                            continue
                        if task["status"] == "pending":
                            store.move_task(task, "ready")
                        if len(active) >= manifest["max_parallel"]:
                            break
                        spec = task["resolved"]
                        per_agent = config["agents"]["config"].get(spec["agent"], {}).get("max_parallel")
                        if per_agent and sum(e["agent_id"] == spec["agent"] for e in active) >= per_agent:
                            continue
                        if spec["isolation"] == "shared":
                            sharing = [e for e in active if e.get("isolation") == "shared"]
                            writers = [e for e in sharing if e.get("permission") != "read_only"]
                            if writers or (spec["permission"] != "read_only" and sharing):
                                continue  # a writer in a shared tree runs alone
                        child, record = launch(store, run_id, task)
                        children.append(child)
                        active.append(record)

            mine = [e for e in store.executions(run_id) if assess(e) == "alive"]
            if not mine and not children:
                break
            time.sleep(0.25)
        status = run_status(store.tasks(run_id), (directory / "cancel").exists())
        if note and status != "completed":
            status = "waiting"
        store.set_run_status(run_id, status, note)
        return status


def manifest_order(store: Store, run_id: str) -> list:
    return store.manifest(run_id)["task_order"]


def start_detached(store: Store, run_id: str) -> None:
    if scheduler_alive(store, run_id):
        raise DelegateError("already_running", f"A scheduler is already working on {run_id}")
    log = open(store.run_dir(run_id) / "scheduler.log", "a")
    child = subprocess.Popen([sys.executable, "-B", str(ENTRY), "_schedule", str(store.root), run_id],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    log.close()
    with store.lock(run_id):
        write_json(store.run_dir(run_id) / "scheduler.json", procs.identity(child.pid))
