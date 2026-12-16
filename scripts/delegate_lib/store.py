"""Durable Run / Task / Execution state (JSON + JSONL). The only module that writes it."""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path

from . import SCHEMA_VERSION
from .util import (DelegateError, check_id, file_lock, new_id, now, read_json, sha256_file, write_json)

ACTIVE_EXEC = ("created", "starting", "submitted", "running", "blocked")
TERMINAL_EXEC = ("completed", "failed", "timed_out", "cancelled")
EXEC_TRANSITIONS = {
    "created": {"starting", "failed", "cancelled", "lost"},
    "starting": {"submitted", "blocked", "failed", "cancelled", "timed_out", "lost"},
    "submitted": {"running", "blocked", "completed", "failed", "timed_out", "cancelled", "lost"},
    "running": {"blocked", "completed", "failed", "timed_out", "cancelled", "lost"},
    "blocked": {"submitted", "running", "completed", "failed", "timed_out", "cancelled", "lost"},
    # 'lost' means the outcome is unknown; only an explicit reconciliation may close it.
    "lost": {"completed", "failed", "cancelled"},
}
TASK_TRANSITIONS = {
    "pending": {"ready", "running", "blocked", "cancelled", "failed"},
    "ready": {"pending", "running", "blocked", "cancelled", "failed"},
    "running": {"completed", "blocked", "failed", "cancelled"},
    "blocked": {"ready", "running", "failed", "cancelled"},
    "completed": {"failed"},
    "failed": set(),
    "cancelled": set(),
}


class Store:
    def __init__(self, state_root: Path):
        self.root = Path(state_root)
        self._held: dict = {}

    @classmethod
    def for_repo(cls, repo: Path) -> "Store":
        return cls(Path(os.environ.get("DELEGATE_STATE_ROOT") or Path(repo) / ".agents" / "delegate" / "state"))

    def ensure(self) -> None:
        (self.root / "runs").mkdir(parents=True, exist_ok=True)
        ignore = self.root / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")  # state never reaches Git by default

    def run_dir(self, run_id: str) -> Path:
        return self.root / "runs" / check_id(run_id, "run")

    @contextlib.contextmanager
    def lock(self, run_id: str):
        if self._held.get(run_id):
            yield
            return
        directory = self.run_dir(run_id)
        if not directory.is_dir():
            raise DelegateError("unknown_run", f"No such run: {run_id}", exit_code=2)
        with file_lock(directory / ".lock"):
            self._held[run_id] = True
            try:
                yield
            finally:
                self._held[run_id] = False

    # -- runs --------------------------------------------------------------
    def create_run(self, manifest: dict, tasks: list) -> None:
        self.ensure()
        directory = self.run_dir(manifest["run_id"])
        for name in ("tasks", "executions", "approvals", "artifacts"):
            (directory / name).mkdir(parents=True, exist_ok=True)
        write_json(directory / "manifest.json", manifest)
        write_json(directory / "state.json", {"schema_version": SCHEMA_VERSION, "status": "planned",
                                              "updated_at": now(), "completed_at": None, "summary": None})
        self.event(manifest["run_id"], "run_created", plan_hash=manifest["plan_hash"])
        for task in tasks:
            self.save_task(task)
            self.event(manifest["run_id"], "task_created", task_id=task["task_id"])

    def manifest(self, run_id: str) -> dict:
        return read_json(self.run_dir(run_id) / "manifest.json")

    def save_manifest(self, manifest: dict) -> None:
        with self.lock(manifest["run_id"]):
            write_json(self.run_dir(manifest["run_id"]) / "manifest.json", manifest)

    def run_state(self, run_id: str) -> dict:
        return read_json(self.run_dir(run_id) / "state.json")

    def set_run_status(self, run_id: str, status: str, summary: str = None) -> None:
        with self.lock(run_id):
            state = self.run_state(run_id)
            if state["status"] == "abandoned":
                return
            changed = state["status"] != status
            state.update(status=status, updated_at=now(), summary=summary or state.get("summary"))
            state["completed_at"] = now() if status in ("completed", "failed", "cancelled", "abandoned") else None
            write_json(self.run_dir(run_id) / "state.json", state)
            if changed:
                self.event(run_id, "status_changed", entity="run", status=status)

    def list_runs(self) -> list:
        base = self.root / "runs"
        return sorted(p.name for p in base.iterdir() if (p / "manifest.json").is_file()) if base.is_dir() else []

    # -- tasks -------------------------------------------------------------
    def task(self, run_id: str, task_id: str) -> dict:
        path = self.run_dir(run_id) / "tasks" / f"{check_id(task_id, 'task')}.json"
        if not path.is_file():
            raise DelegateError("unknown_task", f"No task {task_id} in {run_id}", exit_code=2)
        return read_json(path)

    def tasks(self, run_id: str) -> list:
        return [self.task(run_id, task_id) for task_id in self.manifest(run_id)["task_order"]]

    def save_task(self, task: dict) -> None:
        with self.lock(task["run_id"]):
            write_json(self.run_dir(task["run_id"]) / "tasks" / f"{check_id(task['task_id'], 'task')}.json", task)

    def move_task(self, task: dict, status: str, reopen: bool = False, reason: str = None) -> dict:
        """Change a task's status. Leaving a finished state requires an explicit reopen."""
        current = task["status"]
        if current != status:
            allowed = status in TASK_TRANSITIONS[current] or (reopen and status == "pending")
            if not allowed:
                raise DelegateError("invalid_transition", f"Task {task['task_id']}: {current} -> {status}")
            task["status"] = status
            self.event(task["run_id"], "status_changed", task_id=task["task_id"], entity="task",
                       previous=current, status=status, reopened=reopen)
        task["blocked_reason"] = reason
        self.save_task(task)
        return task

    # -- executions --------------------------------------------------------
    def execution(self, run_id: str, execution_id: str) -> dict:
        path = self.run_dir(run_id) / "executions" / f"{check_id(execution_id, 'execution')}.json"
        if not path.is_file():
            raise DelegateError("unknown_execution", f"No execution {execution_id} in {run_id}", exit_code=2)
        return read_json(path)

    def executions(self, run_id: str) -> list:
        directory = self.run_dir(run_id) / "executions"
        return [read_json(p) for p in sorted(directory.glob("*.json"))]

    def save_execution(self, record: dict) -> None:
        with self.lock(record["run_id"]):
            write_json(self.run_dir(record["run_id"]) / "executions" / f"{record['execution_id']}.json", record)

    def update_execution(self, run_id: str, execution_id: str, status: str = None, **fields) -> dict:
        with self.lock(run_id):
            record = self.execution(run_id, execution_id)
            previous = record["status"]
            if status and status != previous:
                if status not in EXEC_TRANSITIONS.get(previous, set()):
                    raise DelegateError("invalid_transition", f"Execution {execution_id}: {previous} -> {status}")
                record["status"] = status
                if status in TERMINAL_EXEC or status == "lost":
                    record["ended_at"] = record.get("ended_at") or now()
            record.update(fields)
            self.save_execution(record)
            if record["status"] != previous:
                self.event(run_id, "status_changed", task_id=record["task_id"], execution_id=execution_id,
                           entity="execution", previous=previous, status=record["status"])
            return record

    # -- events, approvals, artifacts --------------------------------------
    def event(self, run_id: str, kind: str, task_id: str = None, execution_id: str = None, **payload) -> None:
        line = json.dumps({"event_id": new_id("evt"), "timestamp": now(), "run_id": run_id, "task_id": task_id,
                           "execution_id": execution_id, "type": kind, "payload": payload})
        with file_lock(self.run_dir(run_id) / ".events.lock"):
            with open(self.run_dir(run_id) / "events.jsonl", "a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    def events(self, run_id: str) -> list:
        path = self.run_dir(run_id) / "events.jsonl"
        out = []
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                with contextlib.suppress(json.JSONDecodeError):  # a torn last line after a crash
                    out.append(json.loads(line))
        return out

    def approvals(self, run_id: str) -> list:
        return [read_json(p) for p in sorted((self.run_dir(run_id) / "approvals").glob("*.json"))]

    def add_approval(self, run_id: str, record: dict) -> None:
        with self.lock(run_id):
            write_json(self.run_dir(run_id) / "approvals" / f"{new_id('apr')}.json", record)

    def artifact_dir(self, run_id: str, execution_id: str) -> Path:
        directory = self.run_dir(run_id) / "artifacts" / check_id(execution_id, "execution")
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def add_artifact(self, execution: dict, name: str, kind: str, data, source="agent", trust="untrusted") -> str:
        """Write an artifact and its metadata. Returns the path relative to the run directory."""
        run_id, execution_id = execution["run_id"], execution["execution_id"]
        directory = self.artifact_dir(run_id, execution_id)
        target = (directory / name).resolve()
        if target.parent != directory.resolve():
            raise DelegateError("invalid_artifact_path", f"Artifact name escapes its directory: {name}")
        target.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        relative = str(target.relative_to(self.run_dir(run_id).resolve()))
        meta = {"artifact_id": new_id("art"), "run_id": run_id, "task_id": execution["task_id"],
                "execution_id": execution_id, "type": kind, "path": relative, "created_at": now(),
                "size": target.stat().st_size, "sha256": sha256_file(target), "source": source, "trust": trust}
        with self.lock(run_id):
            with open(self.run_dir(run_id) / "artifacts" / "index.jsonl", "a", encoding="utf-8") as handle:
                handle.write(json.dumps(meta) + "\n")
        self.event(run_id, "artifact_collected", task_id=execution["task_id"], execution_id=execution_id,
                   path=relative, artifact_type=kind)
        return relative

    def artifacts(self, run_id: str) -> list:
        path = self.run_dir(run_id) / "artifacts" / "index.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
