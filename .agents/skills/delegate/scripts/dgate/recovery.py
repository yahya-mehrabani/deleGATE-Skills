"""Recovery and reconciliation (spec 11.8, 11.9).

A timeout or communication failure never proves that a prompt was not
submitted; ambiguous executions are never retried automatically. Reconciliation
inspects actual process/runtime state before recommending a recovery mode.
"""

import os

from . import state as S
from . import vocabulary as V
from . import procman
from .errors import ConflictError, NotFoundError, ValidationError


class RecoveryManager(object):

    def __init__(self, orchestrator):
        self.o = orchestrator
        self.store = orchestrator.store

    def incomplete_runs(self):
        return [m for m in self.store.list_runs()
                if m.get("status") not in V.TERMINAL_RUN_STATES]

    def reconcile(self, run_id):
        """Assess an interrupted run without modifying it. Returns an assessment."""
        manifest = self.store.get_manifest(run_id)
        tasks = {t["task_id"]: t for t in self.store.list_tasks(run_id)}
        from .runtimes import base as runtimes
        registry = runtimes.build_registry()
        assessments = []
        for execution in self.store.list_executions(run_id):
            if execution.get("status") in V.TERMINAL_EXECUTION_STATES:
                continue
            assessment = {
                "execution_id": execution["execution_id"],
                "task_id": execution["task_id"],
                "agent_id": execution["agent_id"],
                "runtime_id": execution["runtime_id"],
                "status": execution["status"],
                "classification": "ambiguous",
                "detail": "",
            }
            proc_meta = execution.get("process") or {}
            runtime = registry.get(execution["runtime_id"])
            if execution["runtime_id"] == "headless":
                pid = proc_meta.get("pid")
                if pid is None:
                    assessment["detail"] = ("no process record; cannot determine "
                                            "whether the prompt was submitted")
                    assessments.append(assessment)
                    continue
                identity_now = procman.process_identity(pid)
                if identity_now is None:
                    if proc_meta.get("finished") or os.path.isfile(
                            os.path.join(self.store.run_dir(run_id),
                                         proc_meta.get("stdout_path") or "___none")):
                        assessment["classification"] = "finalizable"
                        assessment["detail"] = ("process %s has exited; captured output "
                                                "can be finalized" % pid)
                    else:
                        assessment["classification"] = "orphaned"
                        assessment["detail"] = ("process %s is gone and no output was "
                                                "captured; treat as failed after "
                                                "inspection" % pid)
                else:
                    match = procman.identity_matches(proc_meta.get("identity"), identity_now)
                    if match is False:
                        assessment["classification"] = "lost"
                        assessment["detail"] = ("pid %s was reused by another process; "
                                                "execution identity no longer valid" % pid)
                    else:
                        assessment["classification"] = "continue"
                        assessment["detail"] = "process %s is still running" % pid
            else:
                if runtime is not None:
                    try:
                        _updates, normalized, _payload = runtime.poll(
                            execution, self.o.config, self.store)
                        assessment["classification"] = {
                            "running": "continue", "blocked": "continue",
                            "completed": "finalizable", "failed": "finalizable",
                        }.get(normalized, "ambiguous")
                        assessment["detail"] = "runtime reports normalized state: %s" % normalized
                    except Exception as exc:  # noqa: BLE001 - reconciliation must not crash
                        assessment["detail"] = "runtime poll failed: %s" % exc
            worktree = (execution.get("worktree") or {}).get("path")
            if worktree:
                assessment["worktree_present"] = os.path.isdir(worktree)
            assessments.append(assessment)
        # Tasks that never started but have unfinished dependencies.
        blocked = [tid for tid, t in tasks.items()
                   if t["status"] in ("pending", "ready", "blocked")
                   and manifest["status"] not in V.TERMINAL_RUN_STATES]
        return {
            "run_id": run_id,
            "run_status": manifest["status"],
            "executions": assessments,
            "unstarted_tasks": blocked,
            "recommendation": self._recommend(assessments, manifest),
        }

    def _recommend(self, assessments, manifest):
        if not assessments and manifest["status"] == "running":
            return "resume: no active executions; continue scheduling"
        classes = {a["classification"] for a in assessments}
        if "continue" in classes:
            return "resume: some executions are still alive; poll before deciding"
        if "finalizable" in classes:
            return "resume: finalize captured output for exited executions"
        if "ambiguous" in classes or "lost" in classes:
            return ("inspect: ambiguous executions must be resolved manually before "
                    "any retry (a timeout does not prove the prompt was not submitted)")
        return "restart: select failed tasks explicitly after inspection"

    def resume(self, run_id):
        """Finalize exited executions; leave live ones running; reschedule tasks."""
        assessment = self.reconcile(run_id)
        actions = []
        for a in assessment["executions"]:
            if a["classification"] == "finalizable":
                execution = self.store.get_execution(run_id, a["execution_id"])
                runtime_id = execution["runtime_id"]
                from .runtimes import base as runtimes
                runtime = runtimes.build_registry()[runtime_id]
                if runtime_id == "headless":
                    exit_code = (execution.get("process") or {}).get("exit_code") or 0
                    updates, normalized, payload = runtime.finish(
                        execution, exit_code, self.o.config, self.store)
                    self.o._finalize(run_id, execution, exit_code, payload)
                else:
                    self.store.update_execution(
                        run_id, a["execution_id"],
                        lambda ex: ex.update({"status": "unknown"}))
                actions.append({"execution_id": a["execution_id"], "action": "finalized"})
            elif a["classification"] in ("orphaned", "lost"):
                self.store.update_execution(
                    run_id, a["execution_id"],
                    lambda ex: ex.update({"status": "failed",
                                          "failure_class": "process_crash",
                                          "end_time": ex.get("end_time") or S.now_iso()}))
                task_id = a["task_id"]
                task = self.store.get_task(run_id, task_id)
                if task["status"] == "running":
                    self.store.update_task(run_id, task_id,
                                           lambda t: t.update({"status": "failed",
                                                               "failure_class": "process_crash"}))
                actions.append({"execution_id": a["execution_id"], "action": "marked_failed"})
            elif a["classification"] == "ambiguous":
                actions.append({"execution_id": a["execution_id"],
                                "action": "left_ambiguous (no automatic retry)"})
            elif a["classification"] == "continue":
                finalized = self._poll_maybe_finalize(run_id, a["execution_id"])
                if finalized:
                    actions.append({"execution_id": a["execution_id"],
                                    "action": "finalized"})
                else:
                    actions.append({"execution_id": a["execution_id"],
                                    "action": "left_running"})
        self.store.record_event(run_id, "recovery_performed",
                                payload={"mode": "resume", "actions": actions})
        return {"assessment": assessment, "actions": actions}

    def _poll_maybe_finalize(self, run_id, execution_id):
        """Poll one live execution; finalize it if it reached a terminal state."""
        execution = self.store.get_execution(run_id, execution_id)
        from .runtimes import base as runtimes
        runtime = runtimes.build_registry().get(execution["runtime_id"])
        if runtime is None:
            return False
        try:
            updates, normalized, payload = runtime.poll(
                execution, self.o.config, self.store)
        except Exception:  # noqa: BLE001 - recovery must not crash
            return False
        if normalized not in ("completed", "failed"):
            return False
        fresh = self.store.get_execution(run_id, execution_id)
        if execution["runtime_id"] == "headless":
            exit_code = (updates or {}).get("exit_code")
            if exit_code is None:
                exit_code = (fresh.get("process") or {}).get("exit_code") or 0
            runtime.finish(fresh, exit_code, self.o.config, self.store)
            self.o._finalize(run_id, fresh, exit_code, payload)
        else:
            self.store.update_execution(
                run_id, execution_id,
                lambda ex: ex.update({"status": normalized}))
        return True

    def restart_task(self, run_id, task_id):
        """Selective restart: fresh execution IDs after reconciliation."""
        task = self.store.get_task(run_id, task_id)
        if task["status"] not in ("failed", "cancelled", "completed", "blocked", "ready"):
            raise ConflictError(
                "task %s is %s; reconcile first (ambiguous executions are never "
                "retried automatically)" % (task_id, task["status"]))
        active = [ex for ex in self.store.list_executions(run_id, task_id=task_id)
                  if ex["status"] in ("created", "starting", "submitted", "running",
                                      "blocked", "unknown")]
        if active:
            raise ConflictError(
                "task %s still has active executions: %s"
                % (task_id, ", ".join(ex["execution_id"] for ex in active)))
        self.store.update_task(run_id, task_id,
                               lambda t: t.update({"status": "ready",
                                                   "failure_class": None}),
                               force=True)
        self.store.record_event(run_id, "recovery_performed",
                                task_id=task_id,
                                payload={"mode": "selective_restart"})
        return {"task_id": task_id, "status": "ready",
                "note": "previous attempts are preserved; new attempts get new execution IDs"}

    def abandon(self, run_id, reason=None):
        manifest = self.store.get_manifest(run_id)
        if manifest["status"] in V.TERMINAL_RUN_STATES and manifest["status"] != "cancelled":
            raise ConflictError("run %s is already terminal (%s)"
                                % (run_id, manifest["status"]))
        outcomes = self.o.cancel_run(run_id, reason=reason or "abandoned")
        self.store.update_manifest(run_id, lambda m: m.update({"status": "abandoned",
                                                               "abandon_reason": reason}))
        self.store.record_event(run_id, "recovery_performed",
                                payload={"mode": "abandon", "reason": reason})
        return {"run_id": run_id, "status": "abandoned",
                "note": "artifacts and state preserved; nothing deleted",
                "cancellations": outcomes}
