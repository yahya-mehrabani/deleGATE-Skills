"""Run inspection, process reconciliation, selective restart, and abandonment."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
from .errors import StateError, TransitionError
from .process import inspect_process
from .state import EXECUTION_TRANSITIONS
from .util import utc_now

ACTIVE_EXECUTION_STATES = {"starting", "submitted", "running", "blocked", "unknown"}

class RecoveryManager:
    def __init__(self, store):
        self.store = store

    def inspect(self, run_id: str) -> dict[str, Any]:
        manifest = self.store.get_manifest(run_id)
        state = self.store.get_run(run_id)
        tasks = self.store.list_tasks(run_id)
        executions = self.store.list_executions(run_id)
        return {"manifest": manifest, "state": state, "tasks": tasks, "executions": executions,
                "events": self.store.read_events(run_id), "reconciliation": "not_performed"}

    def reconcile(self, run_id: str) -> dict[str, Any]:
        updates = []
        for execution in self.store.list_executions(run_id):
            if execution.get("status") not in ACTIVE_EXECUTION_STATES:
                continue
            process_record = self.store.read_process(run_id, execution["execution_id"])
            if not process_record:
                observed = {"status": "unknown", "identity_verified": False, "reason": "No persisted process identity; prompt submission may be ambiguous"}
            else:
                observed = inspect_process(process_record)
            if observed["status"] == "running" and observed.get("identity_verified"):
                self.store.update_execution(run_id, execution["execution_id"], {"reconciliation": {"observed": observed, "at": utc_now()}})
                updates.append({"execution_id": execution["execution_id"], "status": "running", "action": "preserve_active_process"})
            elif observed["status"] == "not_running":
                result_path = self.store.run_dir(run_id) / "results" / f"{execution['execution_id']}.json"
                if result_path.is_file():
                    result = json.loads(result_path.read_text(encoding="utf-8"))
                    next_status = result.get("status")
                    if next_status in {"completed", "failed", "blocked", "timed_out", "cancelled"}:
                        # Reconcile a crash between result persistence and state update.
                        current = self.store.get_execution(run_id, execution["execution_id"])
                        if next_status in EXECUTION_TRANSITIONS.get(current["status"], set()):
                            self.store.update_execution(run_id, execution["execution_id"], {"reconciliation": {"observed": observed, "at": utc_now()}}, status=next_status)
                        updates.append({"execution_id": execution["execution_id"], "status": next_status, "action": "reconciled_from_persisted_result"})
                    else:
                        self.store.update_execution(run_id, execution["execution_id"], {"reconciliation": {"observed": observed, "at": utc_now(), "reason": "Persisted result status is invalid"}}, status="unknown")
                        updates.append({"execution_id": execution["execution_id"], "status": "unknown", "action": "manual_review_required"})
                else:
                    # No process is alive but it may have accepted the prompt. Never auto-retry.
                    self.store.update_execution(run_id, execution["execution_id"], {"reconciliation": {"observed": observed, "at": utc_now(), "reason": "Process exited without a persisted Result; submission outcome is ambiguous"}}, status="unknown")
                    updates.append({"execution_id": execution["execution_id"], "status": "unknown", "action": "do_not_retry_ambiguous_submission"})
            else:
                self.store.update_execution(run_id, execution["execution_id"], {"reconciliation": {"observed": observed, "at": utc_now()}}, status="unknown")
                updates.append({"execution_id": execution["execution_id"], "status": "unknown", "action": "do_not_signal_unverified_pid"})
        self.store.append_event(run_id, "recovery.reconciled", {"executions": updates})
        return {"run_id": run_id, "reconciled_at": utc_now(), "executions": updates,
                "note": "An ambiguous execution is not retried. Use selective restart only after inspecting its process/runtime state and approving a new attempt."}

    def restart_task(self, run_id: str, task_id: str, reason: str) -> dict[str, Any]:
        if not reason.strip(): raise StateError("Selective restart requires a reason")
        task = self.store.get_task(run_id, task_id)
        if task["status"] not in {"failed", "blocked", "completed"}:
            raise StateError(f"Task state {task['status']} is not eligible for selective restart")
        if task.get("accepted"):
            raise StateError("An accepted Task is terminal and cannot be restarted without creating a new Task")
        executions = [e for e in self.store.list_executions(run_id) if e["task_id"] == task_id]
        if any(e.get("status") in ACTIVE_EXECUTION_STATES for e in executions):
            raise StateError("Task still has an active or ambiguous Execution; reconcile/cancel it before restart")
        # Explicit recovery operation; normal update_task still rejects terminal -> active transitions.
        task["status"] = "ready"
        task["restart_count"] = int(task.get("restart_count", 0)) + 1
        task["restart_reason"] = reason
        task["accepted"] = False
        task["verification_status"] = "not_run"
        task["updated_at"] = utc_now()
        from .util import write_json_file
        with self.store._lock(run_id):
            write_json_file(self.store.run_dir(run_id) / "tasks" / f"{task_id}.json", task)
        run = self.store.get_run(run_id)
        if run["status"] in {"failed", "partial", "blocked"}:
            self.store.update_run(run_id, {"restart_reason": reason}, status="running")
        self.store.append_event(run_id, "recovery.task_restarted", {"task_id": task_id, "reason": reason, "restart_count": task["restart_count"]})
        return task

    def abandon(self, run_id: str, reason: str) -> dict[str, Any]:
        if not reason.strip(): raise StateError("Abandon requires a reason")
        active = [e for e in self.store.list_executions(run_id) if e.get("status") in ACTIVE_EXECUTION_STATES]
        if active:
            raise StateError("Active or ambiguous executions remain. Reconcile or request cancellation before abandoning the Run.")
        run = self.store.update_run(run_id, {"abandon_reason": reason}, status="abandoned")
        self.store.append_event(run_id, "run.abandoned", {"reason": reason})
        return run
