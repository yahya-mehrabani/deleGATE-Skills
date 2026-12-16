"""Durable state store: JSON/JSONL persistence for Runs, Tasks, Executions,
Events, Approvals, and Results.

Layout (spec 11.3):
  .agents/delegate/state/runs/<run-id>/
    manifest.json  state.json  events.jsonl
    tasks/<task-id>.json  executions/<execution-id>.json
    approvals/<approval-id>.json  artifacts/  results/<execution-id>.json

All writes are atomic (temp file + rename + fsync). All mutations take a
per-run lock file. State transitions are validated against the canonical
machines; terminal states are never silently left (an explicit restart
operation records an event before returning a task to `ready`).
"""

import errno
import fcntl
import json
import os
import time

from . import ids as IDS
from . import vocabulary as V
from .errors import ConflictError, NotFoundError, ValidationError
from .security import redact

SCHEMA_VERSION = "1.0"

TASK_TRANSITIONS = {
    "pending": {"ready", "blocked", "cancelled"},
    "ready": {"running", "blocked", "cancelled"},
    "running": {"ready", "blocked", "completed", "failed", "cancelled"},
    "blocked": {"ready", "running", "failed", "cancelled"},
    "completed": set(),
    "failed": {"ready"},        # explicit selective restart only
    "cancelled": {"ready"},     # explicit selective restart only
}

# Note: `submitted` also transitions directly to completed/failed/timed_out.
# Headless processes can finish between two polls, so completion may be
# observed without an intermediate `running` sample (spec 11.5 permits
# additional documented transitions).
EXECUTION_TRANSITIONS = {
    # created -> running mirrors the submitted -> completed shortcut: a fast
    # start can be observed without an intermediate sample (spec 11.5).
    "created": {"starting", "running", "cancelled", "failed"},
    "starting": {"submitted", "running", "failed", "timed_out", "cancelled", "unknown"},
    "submitted": {"running", "blocked", "completed", "failed", "timed_out",
                  "cancelled", "unknown"},
    "running": {"blocked", "completed", "failed", "timed_out", "cancelled", "unknown"},
    "blocked": {"running", "completed", "failed", "cancelled", "unknown"},
    "unknown": {"running", "blocked", "completed", "failed", "timed_out", "cancelled"},
    "completed": set(),
    "failed": set(),
    "timed_out": set(),
    "cancelled": set(),
}

RUN_TRANSITIONS = {
    "created": {"planned", "awaiting_approval", "running", "cancelled", "abandoned", "failed"},
    "planned": {"awaiting_approval", "running", "cancelled", "abandoned"},
    "awaiting_approval": {"planned", "running", "cancelled", "abandoned"},
    "running": {"completed", "failed", "cancelled", "abandoned"},
    # Abandon is meaningful for a cancelled run: state is kept, not deleted.
    "cancelled": {"abandoned"},
    "completed": set(),
    "failed": set(),
    "abandoned": set(),
}


def validate_transition(kind, state, machine, new_state, allow_same=False):
    if new_state == state and allow_same:
        return
    allowed = machine.get(state, set())
    if new_state not in allowed:
        raise ValidationError(
            "invalid %s state transition %s -> %s (allowed: %s)"
            % (kind, state, new_state, ", ".join(sorted(allowed)) or "none")
        )


# ---------------------------------------------------------------- writers ---

def atomic_write(path, data, binary=False):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    tmp = "%s.tmp.%s" % (path, IDS._hex(6))
    mode = "wb" if binary else "w"
    with open(tmp, mode, encoding=None if binary else "utf-8") as fh:
        if binary:
            fh.write(data)
        else:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    os.replace(tmp, path)


def atomic_write_json(path, obj):
    atomic_write(path, json.dumps(obj, indent=2, sort_keys=False) + "\n")


def append_jsonl(path, obj):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    line = json.dumps(obj, separators=(",", ":")) + "\n"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


class RunLock(object):
    """Advisory exclusive lock over a run directory (POSIX flock)."""

    def __init__(self, run_dir, timeout=30):
        self.path = os.path.join(run_dir, ".lock")
        self.timeout = timeout
        self._fh = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._fh = open(self.path, "w")
        deadline = time.time() + self.timeout
        while True:
            try:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.time() > deadline:
                    self._fh.close()
                    raise ConflictError(
                        "timed out acquiring run lock: %s" % self.path,
                        details={"path": self.path},
                    )
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None


# -------------------------------------------------------------- factories ---

def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def make_run(run_id=None, request=None, plan=None, parent_run_id=None, delegation_depth=0):
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id or IDS.new_run_id(),
        "parent_run_id": parent_run_id,
        "delegation_depth": delegation_depth,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "request": redact(request or ""),
        "plan": plan or {},
        "status": "created",
        "task_ids": [],
        "approval_ids": [],
        "summary": None,
        "completed_at": None,
    }


def make_task(run_id, description, *, profile=None, roles=None, objective=None,
              acceptance_criteria=None, dependencies=None, eligible_agents=None,
              mode="single", isolation=None, expected_artifacts=None,
              verification=None, task_id=None):
    return {
        "schema_version": SCHEMA_VERSION,
        "task_id": task_id or IDS.new_task_id(),
        "run_id": run_id,
        "description": description,
        "objective": objective or description,
        "acceptance_criteria": acceptance_criteria or [],
        "profile": profile,
        "roles": roles or [],
        "dependencies": dependencies or [],
        "eligible_agents": eligible_agents or [],
        "mode": mode,
        "isolation": isolation,
        "expected_artifacts": expected_artifacts or [],
        "verification": verification or {},
        "status": "pending",
        "execution_ids": [],
        "verification_status": "not_verified",
        "verification_evidence": [],
        "failure_class": None,
        "artifacts": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }


def make_execution(run_id, task_id, agent_id, runtime_id, *, role=None, profile=None,
                   requested_model=None, requested_effort=None, selection_reason=None,
                   working_dir=None, worktree=None, redundancy_group=None,
                   execution_id=None):
    return {
        "schema_version": SCHEMA_VERSION,
        "execution_id": execution_id or IDS.new_execution_id(),
        "run_id": run_id,
        "task_id": task_id,
        "agent_id": agent_id,
        "agent_display_name": None,
        "adapter_version": None,
        "cli_version": None,
        "runtime_id": runtime_id,
        "runtime_fallback_from": None,
        "role": role,
        "profile": profile,
        "requested_model": requested_model,
        "effective_model": None,
        "requested_effort": requested_effort,
        "effective_effort": None,
        "selection_reason": selection_reason,
        "redundancy_group": redundancy_group,
        "status": "created",
        "prompt_file": None,
        "working_dir": working_dir,
        "worktree": worktree,
        "process": {},
        "argv": None,
        "env_keys": [],
        "start_time": None,
        "end_time": None,
        "duration_seconds": None,
        "exit_code": None,
        "result_ref": None,
        "artifacts": [],
        "errors": [],
        "warnings": [],
        "failure_class": None,
        "cancellation": None,
        "timeout_seconds": None,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }


def make_event(event_type, run_id, *, task_id=None, execution_id=None, payload=None):
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": IDS.new_event_id(),
        "event_type": event_type,
        "timestamp": now_iso(),
        "run_id": run_id,
        "task_id": task_id,
        "execution_id": execution_id,
        "payload": payload or {},
    }


def make_approval(run_id, operation, *, risk="low", requested_by="delegate",
                  scope=None, decision=None, decided_by=None, decided_at=None):
    return {
        "schema_version": SCHEMA_VERSION,
        "approval_id": IDS.new_approval_id(),
        "run_id": run_id,
        "operation": operation,
        "scope": scope or {},
        "risk": risk,
        "requested_by": requested_by,
        "requested_at": now_iso(),
        "decision": decision,
        "decided_by": decided_by,
        "decided_at": decided_at,
    }


def make_artifact(run_id, task_id, execution_id, artifact_type, rel_path, *,
                  source="orchestrator", trust="agent_generated", size=None,
                  sha256=None, created_at=None):
    return {
        "schema_version": SCHEMA_VERSION,
        "artifact_id": IDS.new_artifact_id(),
        "run_id": run_id,
        "task_id": task_id,
        "execution_id": execution_id,
        "type": artifact_type,
        "path": rel_path,
        "created_at": created_at or now_iso(),
        "size": size,
        "sha256": sha256,
        "source": source,
        "trust": trust,
    }


# ------------------------------------------------------------------ store ---

class StateStore(object):
    """JSON/JSONL implementation of the Storage Interface.

    The orchestration logic only sees this class; swapping in a different
    backend later means implementing the same method surface.
    """

    def __init__(self, repo_root):
        self.repo_root = os.path.abspath(repo_root)
        self.state_root = os.path.join(self.repo_root, ".agents", "delegate", "state", "runs")

    # -- paths -------------------------------------------------------------

    def run_dir(self, run_id):
        return os.path.join(self.state_root, run_id)

    def _require_run_dir(self, run_id):
        d = self.run_dir(run_id)
        if not os.path.isdir(d):
            raise NotFoundError("run not found: %s" % run_id, details={"run_id": run_id})
        return d

    # -- run lifecycle -----------------------------------------------------

    def create_run(self, run):
        d = self.run_dir(run["run_id"])
        if os.path.exists(d):
            raise ConflictError("run already exists: %s" % run["run_id"])
        os.makedirs(os.path.join(d, "tasks"), exist_ok=True)
        os.makedirs(os.path.join(d, "executions"), exist_ok=True)
        os.makedirs(os.path.join(d, "approvals"), exist_ok=True)
        os.makedirs(os.path.join(d, "artifacts"), exist_ok=True)
        os.makedirs(os.path.join(d, "results"), exist_ok=True)
        atomic_write_json(os.path.join(d, "manifest.json"), run)
        state = {
            "schema_version": SCHEMA_VERSION,
            "run_id": run["run_id"],
            "status": run["status"],
            "updated_at": now_iso(),
            "tasks": {},
            "executions": {},
            "counters": {},
        }
        atomic_write_json(os.path.join(d, "state.json"), state)
        self.record_event(run["run_id"], "run_created", payload={"status": run["status"]})
        return run

    def get_manifest(self, run_id):
        d = self._require_run_dir(run_id)
        path = os.path.join(d, "manifest.json")
        if not os.path.isfile(path):
            raise NotFoundError("run manifest missing: %s" % run_id)
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def get_state(self, run_id):
        d = self._require_run_dir(run_id)
        with open(os.path.join(d, "state.json"), "r", encoding="utf-8") as fh:
            return json.load(fh)

    def list_runs(self, status=None):
        if not os.path.isdir(self.state_root):
            return []
        runs = []
        for name in sorted(os.listdir(self.state_root)):
            manifest_path = os.path.join(self.state_root, name, "manifest.json")
            if not os.path.isfile(manifest_path):
                continue
            try:
                with open(manifest_path, "r", encoding="utf-8") as fh:
                    manifest = json.load(fh)
            except (OSError, json.JSONDecodeError):
                continue
            if status is None or manifest.get("status") == status:
                runs.append(manifest)
        return runs

    def update_manifest(self, run_id, mutate, event_type=None, event_payload=None,
                        task_id=None, execution_id=None):
        """Atomically mutate the manifest under the run lock, recording an event."""
        d = self._require_run_dir(run_id)
        with RunLock(d):
            manifest = self.get_manifest(run_id)
            old_status = manifest.get("status")
            mutate(manifest)
            manifest["updated_at"] = now_iso()
            if "status" in manifest and manifest["status"] != old_status:
                validate_transition("run", old_status, RUN_TRANSITIONS, manifest["status"])
                self._write_event(d, make_event("status_changed", run_id, task_id=task_id,
                                                execution_id=execution_id,
                                                payload={"entity": "run", "from": old_status,
                                                         "to": manifest["status"]}))
            atomic_write_json(os.path.join(d, "manifest.json"), manifest)
            state = self.get_state(run_id)
            state["status"] = manifest["status"]
            state["updated_at"] = now_iso()
            atomic_write_json(os.path.join(d, "state.json"), state)
            if event_type:
                self._write_event(d, make_event(event_type, run_id, task_id=task_id,
                                                execution_id=execution_id,
                                                payload=event_payload or {}))
            return manifest

    def set_run_status(self, run_id, new_status, *, extra=None):
        def mutate(manifest):
            manifest["status"] = new_status
            if extra:
                manifest.update(extra)
            if new_status in V.TERMINAL_RUN_STATES:
                manifest["completed_at"] = now_iso()
        return self.update_manifest(run_id, mutate)

    # -- tasks -------------------------------------------------------------

    def add_task(self, run_id, task):
        d = self._require_run_dir(run_id)
        with RunLock(d):
            state = self.get_state(run_id)
            if task["task_id"] in state["tasks"]:
                raise ConflictError("task already exists: %s" % task["task_id"])
            for dep in task.get("dependencies") or []:
                if dep not in state["tasks"]:
                    raise ValidationError(
                        "task %s depends on unknown task %s" % (task["task_id"], dep))
            atomic_write_json(os.path.join(d, "tasks", "%s.json" % task["task_id"]), task)
            state["tasks"][task["task_id"]] = {
                "status": task["status"],
                "updated_at": task["updated_at"],
            }
            atomic_write_json(os.path.join(d, "state.json"), state)
            manifest = self.get_manifest(run_id)
            if task["task_id"] not in manifest.get("task_ids", []):
                manifest["task_ids"] = sorted(manifest.get("task_ids", []) + [task["task_id"]])
                atomic_write_json(os.path.join(d, "manifest.json"), manifest)
        self.record_event(run_id, "task_created", task_id=task["task_id"],
                          payload={"status": task["status"], "profile": task.get("profile"),
                                   "roles": task.get("roles")})
        return task

    def get_task(self, run_id, task_id):
        d = self._require_run_dir(run_id)
        path = os.path.join(d, "tasks", "%s.json" % task_id)
        if not os.path.isfile(path):
            raise NotFoundError("task not found: %s" % task_id, details={"task_id": task_id})
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def list_tasks(self, run_id):
        d = self._require_run_dir(run_id)
        out = []
        tdir = os.path.join(d, "tasks")
        for name in sorted(os.listdir(tdir)):
            if name.endswith(".json"):
                with open(os.path.join(tdir, name), "r", encoding="utf-8") as fh:
                    out.append(json.load(fh))
        return out

    def update_task(self, run_id, task_id, mutate, *, event_type=None,
                    event_payload=None, force=False):
        d = self._require_run_dir(run_id)
        with RunLock(d):
            task = self.get_task(run_id, task_id)
            old_status = task["status"]
            mutate(task)
            new_status = task.get("status", old_status)
            if new_status != old_status:
                validate_transition("task", old_status, TASK_TRANSITIONS, new_status)
                if old_status in ("failed", "cancelled") and new_status == "ready" and not force:
                    raise ValidationError(
                        "task %s: leaving terminal state %s requires an explicit restart"
                        % (task_id, old_status))
                if old_status in ("failed", "cancelled") and new_status == "ready":
                    task.setdefault("attempt", 0)
                task["updated_at"] = now_iso()
            atomic_write_json(os.path.join(d, "tasks", "%s.json" % task_id), task)
            state = self.get_state(run_id)
            state["tasks"][task_id] = {"status": task["status"], "updated_at": task["updated_at"]}
            state["updated_at"] = now_iso()
            atomic_write_json(os.path.join(d, "state.json"), state)
            if new_status != old_status:
                self._write_event(d, make_event("status_changed", run_id, task_id=task_id,
                                                payload={"entity": "task", "from": old_status,
                                                         "to": new_status}))
            if event_type:
                self._write_event(d, make_event(event_type, run_id, task_id=task_id,
                                                payload=event_payload or {}))
            return task

    # -- executions --------------------------------------------------------

    def add_execution(self, run_id, execution, *, allow_duplicate=False):
        d = self._require_run_dir(run_id)
        task_id = execution["task_id"]
        with RunLock(d):
            state = self.get_state(run_id)
            if execution["execution_id"] in state["executions"]:
                raise ConflictError("execution already exists: %s" % execution["execution_id"])
            task = self.get_task(run_id, task_id)
            if task["status"] in ("running",) and not allow_duplicate:
                active = self._active_execution_ids(d)
                if active.get(task_id):
                    raise ConflictError(
                        "duplicate execution prevented: task %s already has active execution %s"
                        % (task_id, active[task_id]),
                        details={"task_id": task_id, "active_execution": active[task_id]},
                    )
            atomic_write_json(os.path.join(d, "executions", "%s.json" % execution["execution_id"]),
                              execution)
            state["executions"][execution["execution_id"]] = {
                "task_id": task_id, "status": execution["status"],
                "agent_id": execution["agent_id"], "updated_at": execution["updated_at"],
            }
            atomic_write_json(os.path.join(d, "state.json"), state)
            task = self.get_task(run_id, task_id)
            if execution["execution_id"] not in task.get("execution_ids", []):
                task["execution_ids"] = task.get("execution_ids", []) + [execution["execution_id"]]
                atomic_write_json(os.path.join(d, "tasks", "%s.json" % task_id), task)
        self.record_event(run_id, "execution_created", task_id=task_id,
                          execution_id=execution["execution_id"],
                          payload={"agent_id": execution["agent_id"],
                                   "runtime_id": execution["runtime_id"],
                                   "requested_model": execution.get("requested_model"),
                                   "requested_effort": execution.get("requested_effort")})
        return execution

    def _active_execution_ids(self, run_dir):
        active = {}
        edir = os.path.join(run_dir, "executions")
        for name in os.listdir(edir):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(edir, name), "r", encoding="utf-8") as fh:
                ex = json.load(fh)
            if ex.get("status") in ("created", "starting", "submitted", "running", "blocked", "unknown"):
                active[ex["task_id"]] = ex["execution_id"]
        return active

    def get_execution(self, run_id, execution_id):
        d = self._require_run_dir(run_id)
        path = os.path.join(d, "executions", "%s.json" % execution_id)
        if not os.path.isfile(path):
            raise NotFoundError("execution not found: %s" % execution_id,
                                details={"execution_id": execution_id})
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def list_executions(self, run_id, task_id=None):
        d = self._require_run_dir(run_id)
        out = []
        edir = os.path.join(d, "executions")
        for name in sorted(os.listdir(edir)):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(edir, name), "r", encoding="utf-8") as fh:
                ex = json.load(fh)
            if task_id is None or ex.get("task_id") == task_id:
                out.append(ex)
        return out

    def update_execution(self, run_id, execution_id, mutate, *, event_type=None,
                         event_payload=None, allow_same_state=False):
        d = self._require_run_dir(run_id)
        with RunLock(d):
            execution = self.get_execution(run_id, execution_id)
            old_status = execution["status"]
            mutate(execution)
            new_status = execution.get("status", old_status)
            if new_status != old_status:
                validate_transition("execution", old_status, EXECUTION_TRANSITIONS,
                                    new_status, allow_same=allow_same_state)
                execution["updated_at"] = now_iso()
                if new_status in V.TERMINAL_EXECUTION_STATES:
                    execution["end_time"] = execution.get("end_time") or now_iso()
                    if execution.get("start_time"):
                        try:
                            import datetime
                            t0 = datetime.datetime.strptime(execution["start_time"], "%Y-%m-%dT%H:%M:%SZ")
                            t1 = datetime.datetime.strptime(execution["end_time"], "%Y-%m-%dT%H:%M:%SZ")
                            execution["duration_seconds"] = int((t1 - t0).total_seconds())
                        except ValueError:
                            pass
            else:
                execution["updated_at"] = now_iso()
            atomic_write_json(os.path.join(d, "executions", "%s.json" % execution_id), execution)
            state = self.get_state(run_id)
            state["executions"][execution_id] = {
                "task_id": execution["task_id"], "status": execution["status"],
                "agent_id": execution["agent_id"], "updated_at": execution["updated_at"],
            }
            state["updated_at"] = now_iso()
            atomic_write_json(os.path.join(d, "state.json"), state)
            if new_status != old_status:
                self._write_event(d, make_event("status_changed", run_id,
                                                task_id=execution.get("task_id"),
                                                execution_id=execution_id,
                                                payload={"entity": "execution",
                                                         "from": old_status, "to": new_status}))
            if event_type:
                self._write_event(d, make_event(event_type, run_id,
                                                task_id=execution.get("task_id"),
                                                execution_id=execution_id,
                                                payload=event_payload or {}))
            return execution

    # -- results -----------------------------------------------------------

    def save_result(self, run_id, execution_id, result):
        d = self._require_run_dir(run_id)
        path = os.path.join(d, "results", "%s.json" % execution_id)
        atomic_write_json(path, result)
        return path

    def get_result(self, run_id, execution_id):
        d = self._require_run_dir(run_id)
        path = os.path.join(d, "results", "%s.json" % execution_id)
        if not os.path.isfile(path):
            return None
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    # -- approvals ---------------------------------------------------------

    def save_approval(self, run_id, approval):
        d = self._require_run_dir(run_id)
        path = os.path.join(d, "approvals", "%s.json" % approval["approval_id"])
        atomic_write_json(path, approval)
        self.update_manifest(
            run_id,
            lambda m: m.setdefault("approval_ids", []).append(approval["approval_id"])
            if approval["approval_id"] not in m.get("approval_ids", []) else None,
        )
        self.record_event(run_id, "approval_requested" if approval.get("decision") is None
                          else "approval_recorded",
                          payload={"approval_id": approval["approval_id"],
                                   "operation": approval["operation"],
                                   "decision": approval.get("decision"),
                                   "risk": approval.get("risk")})
        return approval

    def get_approval(self, run_id, approval_id):
        d = self._require_run_dir(run_id)
        path = os.path.join(d, "approvals", "%s.json" % approval_id)
        if not os.path.isfile(path):
            raise NotFoundError("approval not found: %s" % approval_id)
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def list_approvals(self, run_id):
        d = self._require_run_dir(run_id)
        adir = os.path.join(d, "approvals")
        if not os.path.isdir(adir):
            return []
        out = []
        for name in sorted(os.listdir(adir)):
            if name.endswith(".json"):
                with open(os.path.join(adir, name), "r", encoding="utf-8") as fh:
                    out.append(json.load(fh))
        return out

    def has_approved(self, run_id, operation):
        for approval in self.list_approvals(run_id):
            if approval.get("operation") == operation and approval.get("decision") == "approved":
                return approval
        return None

    # -- events ------------------------------------------------------------

    def _write_event(self, run_dir, event):
        event["payload"] = {k: redact(v) if isinstance(v, str) else v
                            for k, v in (event.get("payload") or {}).items()}
        append_jsonl(os.path.join(run_dir, "events.jsonl"), event)

    def record_event(self, run_id, event_type, *, task_id=None, execution_id=None,
                     payload=None):
        d = self._require_run_dir(run_id)
        event = make_event(event_type, run_id, task_id=task_id, execution_id=execution_id,
                           payload=payload)
        with RunLock(d):
            self._write_event(d, event)
        return event

    def read_events(self, run_id, event_type=None):
        d = self._require_run_dir(run_id)
        path = os.path.join(d, "events.jsonl")
        if not os.path.isfile(path):
            return []
        events = []
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event_type is None or event.get("event_type") == event_type:
                    events.append(event)
        return events

    # -- run summary -------------------------------------------------------

    def run_overview(self, run_id):
        manifest = self.get_manifest(run_id)
        state = self.get_state(run_id)
        executions = self.list_executions(run_id)
        return {
            "manifest": manifest,
            "task_statuses": state.get("tasks", {}),
            "executions": [
                {k: ex.get(k) for k in ("execution_id", "task_id", "agent_id", "runtime_id",
                                        "status", "requested_model", "effective_model",
                                        "requested_effort", "effective_effort", "exit_code",
                                        "failure_class", "duration_seconds")}
                for ex in executions
            ],
        }
