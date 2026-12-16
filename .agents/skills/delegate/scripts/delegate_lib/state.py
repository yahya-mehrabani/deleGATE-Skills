"""JSON/JSONL storage with atomic writes, per-run locking, and validated states."""
from __future__ import annotations
import contextlib
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any, Iterator
from .errors import ConfigurationError, DuplicateExecution, StateError, TransitionError
from .util import new_id, utc_now, write_json_file
from .security import redact_text

RUN_TRANSITIONS = {
    "created": {"planned", "blocked", "cancelled", "abandoned"},
    "planned": {"running", "blocked", "abandoned", "cancelled"},
    "running": {"completed", "partial", "failed", "blocked", "cancelled", "abandoned"},
    "partial": {"running", "completed", "failed", "blocked", "cancelled", "abandoned"},
    "blocked": {"planned", "running", "cancelled", "abandoned"},
    "completed": set(), "failed": set(), "cancelled": set(), "abandoned": set(),
}
TASK_TRANSITIONS = {
    "pending": {"ready", "blocked", "cancelled"},
    "ready": {"running", "blocked", "cancelled"},
    "running": {"blocked", "completed", "failed", "cancelled"},
    "blocked": {"ready", "cancelled"},
    "completed": set(), "failed": set(), "cancelled": set(),
}
EXECUTION_TRANSITIONS = {
    "created": {"starting", "blocked", "cancelled"},
    "starting": {"submitted", "running", "blocked", "failed", "cancelled", "timed_out", "unknown"},
    "submitted": {"running", "blocked", "completed", "failed", "cancelled", "timed_out", "unknown"},
    "running": {"blocked", "completed", "failed", "cancelled", "timed_out", "unknown"},
    "blocked": {"running", "failed", "cancelled", "unknown"},
    "unknown": {"running", "completed", "failed", "cancelled", "timed_out"},
    "completed": set(), "failed": set(), "cancelled": set(), "timed_out": set(),
}

class FileLock:
    """Advisory process lock; OS releases it on crash, avoiding stale lock files."""
    def __init__(self, path: Path):
        self.path = path
        self.stream = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open("a+b")
        if os.name == "nt":
            import msvcrt
            self.stream.seek(0)
            if self.path.stat().st_size == 0:
                self.stream.write(b"0")
                self.stream.flush()
            self.stream.seek(0)
            while True:
                try:
                    msvcrt.locking(self.stream.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
        else:
            import fcntl
            fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.stream:
            if os.name == "nt":
                import msvcrt
                self.stream.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                with contextlib.suppress(OSError):
                    fcntl.flock(self.stream.fileno(), fcntl.LOCK_UN)
            self.stream.close()

class JSONStateStore:
    storage_version = "1.0"

    def __init__(self, project_root: Path):
        self.project_root = project_root.resolve()
        self.runs_root = self.project_root / ".agents" / "delegate" / "state" / "runs"
        self.runs_root.mkdir(parents=True, exist_ok=True)

    def run_dir(self, run_id: str) -> Path:
        if not run_id or "/" in run_id or "\\" in run_id or run_id in {".", ".."}:
            raise StateError("Invalid run ID")
        path = (self.runs_root / run_id).resolve()
        if not path.is_relative_to(self.runs_root.resolve()):
            raise StateError("Run path escapes state directory")
        return path

    def _lock(self, run_id: str) -> FileLock:
        return FileLock(self.run_dir(run_id) / ".lock")

    def _read_json(self, path: Path) -> dict[str, Any]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise StateError(f"State file not found: {path}") from exc
        except (json.JSONDecodeError, OSError) as exc:
            raise StateError(f"Cannot read state file {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise StateError(f"State file must contain a JSON object: {path}")
        return data

    def create_run(self, request: str, config: dict[str, Any], parent_run_id: str | None = None) -> dict[str, Any]:
        if parent_run_id is not None:
            raise ConfigurationError("Nested delegation is not implemented; parent Run creation is disabled until descendant budgets, cycle detection, and cancellation propagation are enforced")
        run_id = new_id("run")
        directory = self.run_dir(run_id)
        (directory / "tasks").mkdir(parents=True)
        (directory / "executions").mkdir()
        (directory / "approvals").mkdir()
        (directory / "artifacts").mkdir()
        (directory / "results").mkdir()
        (directory / "verifications").mkdir()
        (directory / "processes").mkdir()
        manifest = {
            "schema_version": self.storage_version, "run_id": run_id,
            "created_at": utc_now(), "parent_run_id": parent_run_id,
            "request": redact_text(request), "config_snapshot": self._safe_config_snapshot(config),
        }
        state = {
            "schema_version": self.storage_version, "run_id": run_id,
            "status": "created", "task_ids": [], "execution_ids": [],
            "approval_ids": [], "summary": None, "completed_at": None,
            "created_at": manifest["created_at"],
        }
        write_json_file(directory / "manifest.json", manifest)
        write_json_file(directory / "state.json", state)
        self.append_event(run_id, "run.created", {"parent_run_id": parent_run_id})
        return {"manifest": manifest, "state": state}

    @staticmethod
    def _sanitize(value: Any) -> Any:
        if isinstance(value, str):
            return redact_text(value)
        if isinstance(value, list):
            return [JSONStateStore._sanitize(item) for item in value]
        if isinstance(value, dict):
            cleaned = {}
            for key, item in value.items():
                if any(term in str(key).lower() for term in ("api_key", "token", "password", "secret", "credential", "private_key")):
                    continue
                cleaned[key] = JSONStateStore._sanitize(item)
            return cleaned
        return value

    @staticmethod
    def _safe_config_snapshot(config: dict[str, Any]) -> dict[str, Any]:
        # Never persist arbitrary process environment or credential-bearing values.
        snapshot = JSONStateStore._sanitize(json.loads(json.dumps(config)))
        snapshot.pop("_meta", None)
        for key in list(snapshot):
            if key.startswith("_"):
                snapshot.pop(key, None)
        return snapshot

    def get_manifest(self, run_id: str) -> dict[str, Any]:
        return self._read_json(self.run_dir(run_id) / "manifest.json")

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self._read_json(self.run_dir(run_id) / "state.json")

    def list_runs(self, incomplete_only: bool = False) -> list[dict[str, Any]]:
        output = []
        for directory in sorted(self.runs_root.iterdir()):
            if not directory.is_dir() or directory.name.startswith("."):
                continue
            try:
                state = self._read_json(directory / "state.json")
                if incomplete_only and state.get("status") in {"completed", "failed", "cancelled", "abandoned"}:
                    continue
                manifest = self._read_json(directory / "manifest.json")
                output.append({"manifest": manifest, "state": state})
            except StateError:
                continue
        return output

    def update_run(self, run_id: str, updates: dict[str, Any], status: str | None = None) -> dict[str, Any]:
        with self._lock(run_id):
            path = self.run_dir(run_id) / "state.json"
            state = self._read_json(path)
            if status:
                current = state.get("status")
                if status != current and status not in RUN_TRANSITIONS.get(current, set()):
                    raise TransitionError(f"Invalid Run transition {current!r} -> {status!r}")
                state["status"] = status
                if status in {"completed", "failed", "cancelled", "abandoned"}:
                    state["completed_at"] = utc_now()
            state.update(self._sanitize(updates))
            state["updated_at"] = utc_now()
            write_json_file(path, state)
        if status:
            self.append_event(run_id, "run.status_changed", {"status": status})
        return state

    def add_task(self, run_id: str, task: dict[str, Any]) -> dict[str, Any]:
        task_id = task.get("task_id") or new_id("task")
        import re
        if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", task_id):
            raise StateError("Task ID must contain only letters, digits, dot, underscore, or hyphen")
        task = self._sanitize(dict(task))
        task.update({"schema_version": self.storage_version, "task_id": task_id, "run_id": run_id})
        task.setdefault("status", "pending")
        task.setdefault("created_at", utc_now())
        task.setdefault("execution_ids", [])
        task.setdefault("artifacts", [])
        task.setdefault("verification_status", "not_run")
        self._validate_task(task)
        with self._lock(run_id):
            state = self.get_run(run_id)
            if task_id in state["task_ids"]:
                raise StateError(f"Task ID already exists: {task_id}")
            write_json_file(self.run_dir(run_id) / "tasks" / f"{task_id}.json", task)
            state["task_ids"].append(task_id)
            write_json_file(self.run_dir(run_id) / "state.json", state)
        self.append_event(run_id, "task.created", {"task_id": task_id, "description": task["description"]})
        return task

    @staticmethod
    def _validate_task(task: dict[str, Any]) -> None:
        if not task.get("description") or not task.get("objective"):
            raise StateError("Task requires description and objective")
        if task.get("status") not in TASK_TRANSITIONS:
            raise StateError("Task has invalid initial status")
        for key in ("dependencies", "roles", "profiles", "acceptance_criteria", "expected_artifacts", "agents", "verification"):
            if key in task and not isinstance(task[key], (list, dict)):
                raise StateError(f"Task field {key} must be an array or object")

    @staticmethod
    def _validate_id(value: str, label: str) -> None:
        import re
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value) or value in {".", ".."}:
            raise StateError(f"Invalid {label}")

    def get_task(self, run_id: str, task_id: str) -> dict[str, Any]:
        self._validate_id(task_id, "task ID")
        return self._read_json(self.run_dir(run_id) / "tasks" / f"{task_id}.json")

    def list_tasks(self, run_id: str) -> list[dict[str, Any]]:
        state = self.get_run(run_id)
        return [self.get_task(run_id, task_id) for task_id in state.get("task_ids", [])]

    def update_task(self, run_id: str, task_id: str, updates: dict[str, Any], status: str | None = None) -> dict[str, Any]:
        with self._lock(run_id):
            path = self.run_dir(run_id) / "tasks" / f"{task_id}.json"
            task = self._read_json(path)
            if status:
                current = task.get("status")
                if status != current and status not in TASK_TRANSITIONS.get(current, set()):
                    raise TransitionError(f"Invalid Task transition {current!r} -> {status!r}")
                task["status"] = status
            task.update(self._sanitize(updates))
            task["updated_at"] = utc_now()
            write_json_file(path, task)
        if status:
            self.append_event(run_id, "task.status_changed", {"task_id": task_id, "status": status})
        return task

    def create_execution(self, run_id: str, task_id: str, execution: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        if not idempotency_key:
            raise StateError("Execution creation requires an idempotency key")
        with self._lock(run_id):
            state = self.get_run(run_id)
            # Idempotency is scoped to an attempt key; same agent can have many independent keys.
            for execution_id in state.get("execution_ids", []):
                existing = self.get_execution(run_id, execution_id)
                if existing.get("idempotency_key") == idempotency_key:
                    raise DuplicateExecution(f"Execution already exists for idempotency key {idempotency_key}: {execution_id}")
            execution_id = new_id("exec")
            execution = dict(execution)
            execution.update({
                "schema_version": self.storage_version, "execution_id": execution_id,
                "run_id": run_id, "task_id": task_id, "idempotency_key": idempotency_key,
                "status": "created", "created_at": utc_now(), "artifacts": [],
                "errors": [], "warnings": [], "cancellation": {"status": "not_requested"},
            })
            for key in ("agent", "runtime", "role", "profile"):
                if not execution.get(key):
                    raise StateError(f"Execution missing required field: {key}")
            write_json_file(self.run_dir(run_id) / "executions" / f"{execution_id}.json", execution)
            state["execution_ids"].append(execution_id)
            write_json_file(self.run_dir(run_id) / "state.json", state)
            task = self.get_task(run_id, task_id)
            task.setdefault("execution_ids", []).append(execution_id)
            write_json_file(self.run_dir(run_id) / "tasks" / f"{task_id}.json", task)
        self.append_event(run_id, "execution.created", {"task_id": task_id, "execution_id": execution_id, "agent": execution["agent"], "runtime": execution["runtime"]})
        return execution

    def get_execution(self, run_id: str, execution_id: str) -> dict[str, Any]:
        self._validate_id(execution_id, "execution ID")
        return self._read_json(self.run_dir(run_id) / "executions" / f"{execution_id}.json")

    def list_executions(self, run_id: str) -> list[dict[str, Any]]:
        state = self.get_run(run_id)
        return [self.get_execution(run_id, eid) for eid in state.get("execution_ids", [])]

    def update_execution(self, run_id: str, execution_id: str, updates: dict[str, Any], status: str | None = None) -> dict[str, Any]:
        with self._lock(run_id):
            path = self.run_dir(run_id) / "executions" / f"{execution_id}.json"
            execution = self._read_json(path)
            if status:
                current = execution.get("status")
                if status != current and status not in EXECUTION_TRANSITIONS.get(current, set()):
                    raise TransitionError(f"Invalid Execution transition {current!r} -> {status!r}")
                execution["status"] = status
            execution.update(self._sanitize(updates))
            execution["updated_at"] = utc_now()
            if status in {"completed", "failed", "cancelled", "timed_out"}:
                execution["ended_at"] = utc_now()
            write_json_file(path, execution)
        if status:
            self.append_event(run_id, "execution.status_changed", {"execution_id": execution_id, "task_id": execution.get("task_id"), "status": status})
        return execution

    def write_result(self, run_id: str, task_id: str, execution_id: str, result: dict[str, Any]) -> Path:
        from .models import Result
        if not isinstance(result, dict):
            raise StateError("Result must be a JSON object")
        result = Result.from_dict(self._sanitize(result)).to_dict()
        result_path = self.run_dir(run_id) / "results" / f"{execution_id}.json"
        if result.get("run_id") != run_id or result.get("task_id") != task_id or result.get("execution_id") != execution_id:
            raise StateError("Result traceability IDs do not match its execution")
        write_json_file(result_path, result)
        self.update_execution(run_id, execution_id, {"result_path": str(result_path.relative_to(self.run_dir(run_id)))})
        self.append_event(run_id, "result.validated", {"execution_id": execution_id, "result_path": str(result_path.relative_to(self.run_dir(run_id)))})
        return result_path

    def write_verification(self, run_id: str, task_id: str, execution_id: str, verification: dict[str, Any]) -> Path:
        from .models import Verification
        if not isinstance(verification, dict):
            raise StateError("Verification must be a JSON object")
        verification = Verification.from_dict(self._sanitize(verification)).to_dict()
        if verification.get("run_id") != run_id or verification.get("task_id") != task_id or verification.get("execution_id") != execution_id:
            raise StateError("Verification traceability IDs do not match")
        path = self.run_dir(run_id) / "verifications" / f"{execution_id}.json"
        write_json_file(path, verification)
        self.update_task(run_id, task_id, {"verification_status": verification.get("status")})
        self.append_event(run_id, "verification.completed", {"task_id": task_id, "execution_id": execution_id, "status": verification.get("status")})
        return path

    def record_approval(self, run_id: str, operation: str, decision: str, actor: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        if decision not in {"approved", "denied"}:
            raise StateError("Approval decision must be approved or denied")
        details = self._sanitize(details or {})
        approval = {
            "schema_version": self.storage_version, "approval_id": new_id("approval"),
            "run_id": run_id, "operation": operation, "decision": decision,
            "actor": redact_text(actor), "details": details, "created_at": utc_now(),
        }
        write_json_file(self.run_dir(run_id) / "approvals" / f"{approval['approval_id']}.json", approval)
        with self._lock(run_id):
            state = self.get_run(run_id)
            state.setdefault("approval_ids", []).append(approval["approval_id"])
            write_json_file(self.run_dir(run_id) / "state.json", state)
        self.append_event(run_id, f"approval.{decision}", {"approval_id": approval["approval_id"], "operation": operation, "actor": actor})
        return approval

    def has_approval(self, run_id: str, operation: str) -> bool:
        state = self.get_run(run_id)
        for approval_id in state.get("approval_ids", []):
            path = self.run_dir(run_id) / "approvals" / f"{approval_id}.json"
            approval = self._read_json(path)
            if approval.get("operation") == operation and approval.get("decision") == "approved":
                return True
        return False

    def append_event(self, run_id: str, event_type: str, payload: dict[str, Any] | None = None, task_id: str | None = None, execution_id: str | None = None) -> dict[str, Any]:
        payload = self._sanitize(payload or {})
        event = {
            "schema_version": self.storage_version, "event_id": new_id("event"),
            "timestamp": utc_now(), "run_id": run_id, "task_id": task_id,
            "execution_id": execution_id, "event_type": redact_text(event_type), "payload": payload,
        }
        path = self.run_dir(run_id) / "events.jsonl"
        with self._lock(run_id):
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        return event

    def read_events(self, run_id: str) -> list[dict[str, Any]]:
        path = self.run_dir(run_id) / "events.jsonl"
        if not path.exists(): return []
        events = []
        with path.open("r", encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip(): continue
                try: events.append(json.loads(line))
                except json.JSONDecodeError as exc: raise StateError(f"Invalid event log line {number}: {exc}") from exc
        return events

    def run_cancel_requested(self, run_id: str) -> bool:
        return (self.run_dir(run_id) / "processes" / "cancel-run.json").exists()

    def cancel_requested(self, run_id: str, execution_id: str) -> bool:
        return self.run_cancel_requested(run_id) or (self.run_dir(run_id) / "processes" / f"cancel-{execution_id}.json").exists()

    def update_run_cancellation(self, run_id: str, status: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        if status not in {"requested", "accepted", "termination_initiated", "terminated", "outcome_unknown"}:
            raise StateError(f"Invalid Run cancellation status: {status}")
        path = self.run_dir(run_id) / "processes" / "cancel-run.json"
        if not path.is_file():
            raise StateError("No Run-level cancellation request exists")
        current = self._read_json(path)
        current.update(self._sanitize(details or {}))
        current["status"] = status
        current["updated_at"] = utc_now()
        write_json_file(path, current)
        self.append_event(run_id, "run.cancellation_status", {"status": status, **(details or {})})
        return current

    def request_cancel(self, run_id: str, execution_id: str | None = None, actor: str = "user") -> dict[str, Any]:
        directory = self.run_dir(run_id) / "processes"
        if execution_id:
            run_state = self.get_run(run_id)
            if run_state.get("status") in {"completed", "failed", "cancelled", "abandoned"}:
                raise StateError(f"Run is terminal ({run_state['status']}); no further Execution can be cancelled")
            target = self.get_execution(run_id, execution_id)
            if target.get("status") in {"completed", "failed", "cancelled", "timed_out"}:
                raise StateError(f"Execution is terminal ({target['status']}) and cannot be cancelled")
            cancel = {"requested": True, "status": "requested", "requested_at": utc_now(), "actor": actor}
            write_json_file(directory / f"cancel-{execution_id}.json", cancel)
            process_exists = self.read_process(run_id, execution_id) is not None
            if target.get("status") == "created" or (target.get("status") == "blocked" and not process_exists):
                cancel.update({"status": "terminated", "terminated_at": utc_now(), "note": "Execution had not started"})
                self.update_execution(run_id, execution_id, {"cancellation": cancel}, status="cancelled")
            else:
                self.update_execution(run_id, execution_id, {"cancellation": cancel})
            self.append_event(run_id, "cancellation.requested", {"actor": actor, "status": cancel["status"]}, execution_id=execution_id)
            return {"requested": 1, "executions": [{"execution_id": execution_id, **cancel}]}

        run_state = self.get_run(run_id)
        if run_state.get("status") in {"completed", "failed", "cancelled", "abandoned"}:
            return {"requested": 0, "executions": [], "run_status": run_state.get("status"), "note": "Run is already terminal"}
        run_cancel = {"requested": True, "status": "requested", "requested_at": utc_now(), "actor": actor}
        write_json_file(directory / "cancel-run.json", run_cancel)
        targets = [e for e in self.list_executions(run_id) if e.get("status") in {"created", "starting", "submitted", "running", "blocked", "unknown"}]
        results = []
        for execution in targets:
            eid = execution["execution_id"]
            cancel = {"requested": True, "status": "requested", "requested_at": run_cancel["requested_at"], "actor": actor, "scope": "run"}
            write_json_file(directory / f"cancel-{eid}.json", cancel)
            has_process = self.read_process(run_id, eid) is not None
            if execution.get("status") == "created" or (execution.get("status") == "blocked" and not has_process):
                cancel.update({"status": "terminated", "terminated_at": utc_now(), "note": "Execution had not started"})
                self.update_execution(run_id, eid, {"cancellation": cancel}, status="cancelled")
            else:
                self.update_execution(run_id, eid, {"cancellation": cancel})
            self.append_event(run_id, "cancellation.requested", {"actor": actor, "scope": "run", "status": cancel["status"]}, execution_id=eid)
            results.append({"execution_id": eid, **cancel})

        # Tasks not yet submitted to a worker are cancelled immediately. Running
        # Tasks are left to their Execution supervisors or the scheduler's run
        # cancellation check so accepted work is not misreported prematurely.
        for task in self.list_tasks(run_id):
            if task.get("status") in {"pending", "ready"}:
                self.update_task(run_id, task["task_id"], {"cancel_reason": "Run cancellation requested"}, status="cancelled")

        remaining = [e for e in self.list_executions(run_id) if e.get("status") in {"starting", "submitted", "running", "blocked", "unknown"}]
        running_tasks = [t for t in self.list_tasks(run_id) if t.get("status") == "running"]
        if not remaining:
            # A scheduler worker may have marked a Task running before it created
            # an Execution. Once the Run cancellation marker exists, that worker
            # is forbidden from starting new work; close these Tasks explicitly.
            for task in running_tasks:
                self.update_task(run_id, task["task_id"], {
                    "cancel_reason": "Run cancelled before an active Execution remained"
                }, status="cancelled")
            current = self.get_run(run_id)
            if current.get("status") != "cancelled":
                self.update_run(run_id, {"cancellation_requested_at": run_cancel["requested_at"]}, status="cancelled")
            self.update_run_cancellation(run_id, "terminated", {"terminated_at": utc_now()})
        else:
            self.update_run_cancellation(run_id, "accepted", {"active_execution_count": len(remaining)})
            self.append_event(run_id, "run.cancellation_requested", {"actor": actor, "execution_count": len(results)})
        return {"requested": len(results), "executions": results, "run_cancellation": run_cancel}

    def write_process(self, run_id: str, execution_id: str, process_data: dict[str, Any]) -> Path:
        path = self.run_dir(run_id) / "processes" / f"{execution_id}.json"
        write_json_file(path, process_data)
        return path

    def read_process(self, run_id: str, execution_id: str) -> dict[str, Any] | None:
        path = self.run_dir(run_id) / "processes" / f"{execution_id}.json"
        return self._read_json(path) if path.exists() else None
