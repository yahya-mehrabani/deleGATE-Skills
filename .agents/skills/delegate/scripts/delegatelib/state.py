"""Durable state store: Runs, Tasks, Executions, Approvals.

Layout (under <repo>/.agents/delegate/state/runs/<run-id>/):
  manifest.json   — run identity, request, config snapshot, status
  state.json      — summarized current state (status of every task/execution)
  events.jsonl    — append-only audit trail
  tasks/<task-id>.json
  executions/<execution-id>.json
  approvals/<approval-id>.json
  artifacts/      — collected artifacts, grouped by task/execution

All writes are atomic; all mutations happen under a per-run lock; all status
changes are validated against the state machines below; terminal states can
never silently become active again. A new attempt always gets a new Execution
ID (spec §11.5).
"""

import json
import os

from . import events as events_lib
from . import ids as ids_lib
from .atomicio import read_json, read_jsonl, write_json_atomic
from .errors import NotFoundError, StateError
from .locking import FileLock

STATE_SCHEMA_VERSION = "1.0"

RUN_STATES = ["created", "awaiting_approval", "running", "completed", "failed", "cancelled", "abandoned"]
RUN_TERMINAL = ["completed", "failed", "cancelled", "abandoned"]
TASK_STATES = ["pending", "ready", "running", "blocked", "completed", "failed", "cancelled"]
TASK_TERMINAL = ["completed", "failed", "cancelled"]
EXEC_STATES = [
    "created", "starting", "submitted", "running", "blocked",
    "completed", "failed", "timed_out", "cancelled",
]
EXEC_TERMINAL = ["completed", "failed", "timed_out", "cancelled"]

TRANSITIONS = {
    "run": {
        "created": {"awaiting_approval", "running", "cancelled", "abandoned"},
        "awaiting_approval": {"running", "cancelled", "abandoned"},
        "running": {"completed", "failed", "cancelled", "awaiting_approval"},
        "completed": set(),
        "failed": set(),
        "cancelled": set(),
        "abandoned": set(),
    },
    "task": {
        "pending": {"ready", "blocked", "cancelled"},
        "ready": {"running", "blocked", "cancelled"},
        "running": {"completed", "failed", "blocked", "cancelled"},
        "blocked": {"ready", "cancelled"},
        # failed/cancelled are terminal in normal operation; the ONLY path back
        # to ready is the explicit, user-authorized selective restart (spec
        # §11.9), which creates a NEW execution id and preserves the old attempt.
        "failed": {"ready"},
        "completed": set(),
        "cancelled": {"ready"},
    },
    "execution": {
        "created": {"starting", "cancelled", "failed"},
        "starting": {"submitted", "running", "failed", "cancelled"},
        "submitted": {"running", "failed", "cancelled"},
        "running": {"completed", "failed", "timed_out", "blocked", "cancelled"},
        "blocked": {"running", "failed", "cancelled"},
        "completed": set(),
        "failed": set(),
        "timed_out": set(),
        "cancelled": set(),
    },
}


def _validate_transition(kind, current, new):
    allowed = TRANSITIONS[kind].get(current)
    if allowed is None:
        raise StateError(f"unknown {kind} state: {current!r}")
    if new not in allowed:
        raise StateError(
            f"invalid {kind} transition {current!r} -> {new!r}; allowed: {sorted(allowed)}"
        )


class Store:
    def __init__(self, repo_root):
        self.repo_root = os.path.abspath(repo_root)
        self.state_root = os.path.join(self.repo_root, ".agents", "delegate", "state", "runs")

    def ensure_gitignore(self):
        """State and artifacts must never be committed (spec §11.3). Idempotent."""
        gitignore = os.path.join(self.repo_root, ".gitignore")
        required = ".agents/delegate/state/"
        try:
            existing = open(gitignore, "r", encoding="utf-8").read() if os.path.isfile(gitignore) else ""
        except OSError:
            existing = ""
        if required not in existing:
            with open(gitignore, "a", encoding="utf-8") as handle:
                if existing and not existing.endswith("\n"):
                    handle.write("\n")
                handle.write(f"# Delegate orchestration state (auto-managed)\n{required}\n")

    # ------------------------------------------------------------------ paths
    def run_dir(self, run_id):
        return os.path.join(self.state_root, run_id)

    def require_run_dir(self, run_id):
        path = self.run_dir(run_id)
        if not os.path.isdir(path):
            raise NotFoundError(f"run not found: {run_id}")
        return path

    def lock(self, run_id):
        return FileLock(os.path.join(self.run_dir(run_id), "lock"))

    # ------------------------------------------------------------------- runs
    def create_run(self, request, config_snapshot=None, parent_run_id=None,
                   nesting_depth=0, mode=None, requested_runtime=None):
        self.ensure_gitignore()
        run_id = ids_lib.new_run_id()
        run_dir = self.run_dir(run_id)
        os.makedirs(os.path.join(run_dir, "tasks"), exist_ok=True)
        os.makedirs(os.path.join(run_dir, "executions"), exist_ok=True)
        os.makedirs(os.path.join(run_dir, "approvals"), exist_ok=True)
        os.makedirs(os.path.join(run_dir, "artifacts"), exist_ok=True)
        manifest = {
            "schema_version": STATE_SCHEMA_VERSION,
            "run_id": run_id,
            "created_at": events_lib.now_iso(),
            "parent_run_id": parent_run_id,
            "nesting_depth": nesting_depth,
            "request": request,
            "mode": mode,
            "requested_runtime": requested_runtime,
            "config_snapshot": config_snapshot or {},
            "status": "created",
            "completed_at": None,
            "summary": None,
        }
        write_json_atomic(os.path.join(run_dir, "manifest.json"), manifest)
        self._write_state(run_dir, run_id, "created", {}, {})
        with self.lock(run_id):
            events_lib.append_event(run_dir, run_id, "run_created", {"request": request[:2000]})
        return manifest

    def get_manifest(self, run_id):
        return read_json(os.path.join(self.require_run_dir(run_id), "manifest.json"))

    def get_state(self, run_id):
        return read_json(os.path.join(self.require_run_dir(run_id), "state.json"))

    def list_runs(self):
        runs = []
        if not os.path.isdir(self.state_root):
            return runs
        for run_id in sorted(os.listdir(self.state_root)):
            manifest_path = os.path.join(self.state_root, run_id, "manifest.json")
            if os.path.isfile(manifest_path):
                try:
                    runs.append(read_json(manifest_path))
                except (json.JSONDecodeError, OSError):
                    continue
        return runs

    def find_incomplete_runs(self):
        return [r for r in self.list_runs() if r.get("status") not in RUN_TERMINAL]

    def set_run_status(self, run_id, new_status, summary=None):
        run_dir = self.require_run_dir(run_id)
        with self.lock(run_id):
            manifest = self.get_manifest(run_id)
            _validate_transition("run", manifest["status"], new_status)
            previous_status = manifest["status"]
            manifest["status"] = new_status
            if summary is not None:
                manifest["summary"] = summary
            if new_status in RUN_TERMINAL:
                manifest["completed_at"] = events_lib.now_iso()
            write_json_atomic(os.path.join(run_dir, "manifest.json"), manifest)
            state = self.get_state(run_id)
            self._write_state(run_dir, run_id, new_status, state.get("tasks", {}), state.get("executions", {}))
            events_lib.append_event(
                run_dir, run_id, "run_status_changed", {"from": previous_status, "to": new_status}
            )
        return manifest

    # ------------------------------------------------------------------ tasks
    def create_task(self, run_id, fields):
        run_dir = self.require_run_dir(run_id)
        task_id = ids_lib.new_task_id()
        now = events_lib.now_iso()
        task = {
            "task_id": task_id,
            "run_id": run_id,
            "title": fields.get("title") or (fields.get("description") or "task")[:80],
            "description": fields.get("description", ""),
            "objective": fields.get("objective"),
            "acceptance_criteria": fields.get("acceptance_criteria") or [],
            "profiles": fields.get("profiles") or [],
            "roles": fields.get("roles") or [],
            "eligible_agents": fields.get("eligible_agents") or [],
            "dependencies": fields.get("dependencies") or [],
            "isolation": fields.get("isolation"),
            "modifies_repo": fields.get("modifies_repo"),
            "expected_artifacts": fields.get("expected_artifacts") or [],
            "verification": fields.get("verification"),
            "redundancy": fields.get("redundancy"),
            "delegation_mode": fields.get("delegation_mode"),
            "requested_model": fields.get("requested_model"),
            "requested_effort": fields.get("requested_effort"),
            "timeout_seconds": fields.get("timeout_seconds"),
            "status": "pending",
            "created_at": now,
            "updated_at": now,
            "assigned_executions": [],
            "verification_status": "unverified",
            "verification_results": [],
            "adjudication": None,
            "integration": None,
            "artifacts": [],
            "failure": None,
            "blocked_reason": None,
        }
        with self.lock(run_id):
            self._check_dependencies_exist(run_id, task["dependencies"])
            write_json_atomic(os.path.join(run_dir, "tasks", f"{task_id}.json"), task)
            events_lib.append_event(run_dir, run_id, "task_created", {"title": task["title"]}, task_id=task_id)
            self._refresh_state(run_dir, run_id)
        return task

    def get_task(self, run_id, task_id):
        path = os.path.join(self.require_run_dir(run_id), "tasks", f"{task_id}.json")
        if not os.path.isfile(path):
            raise NotFoundError(f"task not found: {task_id}")
        return read_json(path)

    def list_tasks(self, run_id):
        tasks_dir = os.path.join(self.require_run_dir(run_id), "tasks")
        tasks = []
        for name in sorted(os.listdir(tasks_dir)):
            if name.endswith(".json"):
                tasks.append(read_json(os.path.join(tasks_dir, name)))
        return tasks

    def update_task(self, run_id, task_id, fields=None, status=None, event=None, event_payload=None):
        run_dir = self.require_run_dir(run_id)
        with self.lock(run_id):
            task = self.get_task(run_id, task_id)
            if status is not None:
                _validate_transition("task", task["status"], status)
                old = task["status"]
                task["status"] = status
                events_lib.append_event(
                    run_dir, run_id, "task_status_changed",
                    {"from": old, "to": status}, task_id=task_id,
                )
            for key, value in (fields or {}).items():
                task[key] = value
            task["updated_at"] = events_lib.now_iso()
            write_json_atomic(os.path.join(run_dir, "tasks", f"{task_id}.json"), task)
            if event:
                events_lib.append_event(run_dir, run_id, event, event_payload or {}, task_id=task_id)
            self._refresh_state(run_dir, run_id)
        return task

    # ------------------------------------------------------------- executions
    def create_execution(self, run_id, task_id, fields):
        run_dir = self.require_run_dir(run_id)
        self.get_task(run_id, task_id)
        execution_id = ids_lib.new_execution_id()
        now = events_lib.now_iso()
        execution = {
            "execution_id": execution_id,
            "run_id": run_id,
            "task_id": task_id,
            "agent": fields.get("agent"),
            "runtime": fields.get("runtime"),
            "role": fields.get("role"),
            "profile": fields.get("profile"),
            "requested_model": fields.get("requested_model"),
            "requested_effort": fields.get("requested_effort"),
            "effective_model": fields.get("effective_model"),
            "effective_effort": fields.get("effective_effort"),
            "adapter_version": fields.get("adapter_version"),
            "cli_version": fields.get("cli_version"),
            "selection_reason": fields.get("selection_reason"),
            "attempt": fields.get("attempt", 1),
            "redundant_group": fields.get("redundant_group"),
            "status": "created",
            "created_at": now,
            "started_at": None,
            "ended_at": None,
            "duration_seconds": None,
            "process": None,
            "worktree": None,
            "result": None,
            "result_validation": None,
            "artifacts": [],
            "logs": {},
            "prompt_file": None,
            "errors": [],
            "warnings": [],
            "cancellation": None,
            "recovery": fields.get("recovery"),
        }
        with self.lock(run_id):
            write_json_atomic(os.path.join(run_dir, "executions", f"{execution_id}.json"), execution)
            events_lib.append_event(
                run_dir, run_id, "execution_created",
                {"agent": execution["agent"], "runtime": execution["runtime"]},
                task_id=task_id, execution_id=execution_id,
            )
            self._refresh_state(run_dir, run_id)
        return execution

    def get_execution(self, run_id, execution_id):
        path = os.path.join(self.require_run_dir(run_id), "executions", f"{execution_id}.json")
        if not os.path.isfile(path):
            raise NotFoundError(f"execution not found: {execution_id}")
        return read_json(path)

    def list_executions(self, run_id, task_id=None):
        exec_dir = os.path.join(self.require_run_dir(run_id), "executions")
        executions = []
        for name in sorted(os.listdir(exec_dir)):
            if not name.endswith(".json"):
                continue
            execution = read_json(os.path.join(exec_dir, name))
            if task_id is None or execution.get("task_id") == task_id:
                executions.append(execution)
        return executions

    def active_executions(self, run_id, task_id=None):
        executions = self.list_executions(run_id, task_id)
        return [e for e in executions if e.get("status") not in EXEC_TERMINAL]

    def update_execution(self, run_id, execution_id, fields=None, status=None,
                         event=None, event_payload=None):
        run_dir = self.require_run_dir(run_id)
        with self.lock(run_id):
            execution = self.get_execution(run_id, execution_id)
            if status is not None:
                _validate_transition("execution", execution["status"], status)
                old = execution["status"]
                execution["status"] = status
                if status in EXEC_TERMINAL:
                    execution["ended_at"] = events_lib.now_iso()
                    if execution.get("started_at"):
                        from datetime import datetime

                        started = datetime.strptime(execution["started_at"], "%Y-%m-%dT%H:%M:%SZ")
                        ended = datetime.strptime(execution["ended_at"], "%Y-%m-%dT%H:%M:%SZ")
                        execution["duration_seconds"] = round((ended - started).total_seconds(), 3)
                event_type = event or "execution_status_changed"
                events_lib.append_event(
                    run_dir, run_id, event_type,
                    {"from": old, "to": status, **(event_payload or {})},
                    task_id=execution.get("task_id"), execution_id=execution_id,
                )
            for key, value in (fields or {}).items():
                execution[key] = value
            write_json_atomic(os.path.join(run_dir, "executions", f"{execution_id}.json"), execution)
            self._refresh_state(run_dir, run_id)
        return execution

    # -------------------------------------------------------------- approvals
    def record_approval(self, run_id, operation, plan_hash=None, approver=None, note=None, granted=True):
        run_dir = self.require_run_dir(run_id)
        approval_id = ids_lib.new_approval_id()
        approval = {
            "approval_id": approval_id,
            "run_id": run_id,
            "operation": operation,
            "plan_hash": plan_hash,
            "approver": approver,
            "note": note,
            "granted": granted,
            "created_at": events_lib.now_iso(),
        }
        with self.lock(run_id):
            write_json_atomic(os.path.join(run_dir, "approvals", f"{approval_id}.json"), approval)
            events_lib.append_event(
                run_dir, run_id, "approval_granted" if granted else "approval_denied",
                {"operation": operation, "plan_hash": plan_hash, "approval_id": approval_id},
            )
        return approval

    def list_approvals(self, run_id):
        approvals_dir = os.path.join(self.require_run_dir(run_id), "approvals")
        approvals = []
        if os.path.isdir(approvals_dir):
            for name in sorted(os.listdir(approvals_dir)):
                if name.endswith(".json"):
                    approvals.append(read_json(os.path.join(approvals_dir, name)))
        return approvals

    def has_approval(self, run_id, operation, plan_hash=None):
        for approval in self.list_approvals(run_id):
            if not approval.get("granted") or approval.get("operation") != operation:
                continue
            if plan_hash is not None and approval.get("plan_hash") not in (None, plan_hash):
                continue
            return approval
        return None

    # ----------------------------------------------------------------- events
    def events(self, run_id, **filters):
        return events_lib.read_events(self.require_run_dir(run_id), **filters)

    # ----------------------------------------------------------------- private
    def _check_dependencies_exist(self, run_id, dependencies):
        known = {t["task_id"] for t in self.list_tasks(run_id)}
        for dep in dependencies:
            if dep not in known:
                raise StateError(f"task dependency does not exist: {dep}")

    def _refresh_state(self, run_dir, run_id):
        manifest = read_json(os.path.join(run_dir, "manifest.json"))
        tasks = {}
        tasks_dir = os.path.join(run_dir, "tasks")
        if os.path.isdir(tasks_dir):
            for name in sorted(os.listdir(tasks_dir)):
                if name.endswith(".json"):
                    t = read_json(os.path.join(tasks_dir, name))
                    tasks[t["task_id"]] = {
                        "status": t["status"],
                        "profiles": t.get("profiles", []),
                        "roles": t.get("roles", []),
                        "dependencies": t.get("dependencies", []),
                        "verification_status": t.get("verification_status", "unverified"),
                    }
        executions = {}
        exec_dir = os.path.join(run_dir, "executions")
        if os.path.isdir(exec_dir):
            for name in sorted(os.listdir(exec_dir)):
                if name.endswith(".json"):
                    e = read_json(os.path.join(exec_dir, name))
                    executions[e["execution_id"]] = {
                        "task_id": e.get("task_id"),
                        "agent": e.get("agent"),
                        "status": e.get("status"),
                        "attempt": e.get("attempt", 1),
                    }
        self._write_state(run_dir, run_id, manifest["status"], tasks, executions)

    def _write_state(self, run_dir, run_id, status, tasks, executions):
        write_json_atomic(
            os.path.join(run_dir, "state.json"),
            {
                "schema_version": STATE_SCHEMA_VERSION,
                "run_id": run_id,
                "status": status,
                "tasks": tasks,
                "executions": executions,
                "updated_at": events_lib.now_iso(),
            },
        )
