"""Storage abstraction and JSON/JSONL atomic file-locked implementation."""

from __future__ import annotations

import fcntl
import json
import os
import uuid
from abc import ABC, abstractmethod
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .common import (
    EXEC_TRANSITIONS,
    Refused,
    RepoPaths,
    SCHEMA_VERSION,
    TASK_TERMINAL,
    TASK_TRANSITIONS,
    TERMINAL_EXEC,
    atomic_write_json,
    now_iso,
    read_json,
)
from .schemas import load_schema, validate_schema


class StorageBackend(ABC):
    """Abstract storage interface so JSON/JSONL can be swapped (e.g. SQLite/MCP) without changing orchestration."""

    @abstractmethod
    @contextmanager
    def lock_run(self, run_id: str) -> Iterator[None]:
        raise NotImplementedError

    @abstractmethod
    def create_run(self, manifest: dict[str, Any], state: dict[str, Any]) -> Path:
        raise NotImplementedError

    @abstractmethod
    def list_run_ids(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def run_dir(self, run_id: str) -> Path:
        raise NotImplementedError

    @abstractmethod
    def load_manifest(self, run_id: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def load_state(self, run_id: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def save_state(self, run_id: str, state: dict[str, Any]) -> None:
        raise NotImplementedError

    @abstractmethod
    def load_task(self, run_id: str, task_id: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def save_task(self, run_id: str, task: dict[str, Any]) -> None:
        raise NotImplementedError

    @abstractmethod
    def all_tasks(self, run_id: str) -> dict[str, dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def load_execution(self, run_id: str, execution_id: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def save_execution(self, run_id: str, execution: dict[str, Any]) -> None:
        raise NotImplementedError

    @abstractmethod
    def all_executions(self, run_id: str) -> dict[str, dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def save_approval(self, run_id: str, approval: dict[str, Any]) -> None:
        raise NotImplementedError

    @abstractmethod
    def all_approvals(self, run_id: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def save_result(self, run_id: str, execution_id: str, result: dict[str, Any]) -> Path:
        raise NotImplementedError

    @abstractmethod
    def load_result(self, run_id: str, execution_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    @abstractmethod
    def save_plan(self, run_id: str, plan: dict[str, Any]) -> Path:
        raise NotImplementedError

    @abstractmethod
    def save_adjudication(self, run_id: str, adjudication: dict[str, Any]) -> Path:
        raise NotImplementedError

    @abstractmethod
    def emit_event(
        self,
        run_id: str,
        event_type: str,
        task_id: str | None = None,
        execution_id: str | None = None,
        **payload: Any,
    ) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def read_events(self, run_id: str) -> list[dict[str, Any]]:
        raise NotImplementedError


class JsonFileStorageBackend(StorageBackend):
    """JSON/JSONL persistent store under .agents/delegate/state/runs/<run-id>/."""

    def __init__(self, paths: RepoPaths | None = None):
        self.paths = paths or RepoPaths()

    def run_dir(self, run_id: str) -> Path:
        if "/" in run_id or "\\" in run_id or run_id in (".", ".."):
            raise Refused(f"invalid run_id: {run_id!r}")
        d = self.paths.runs_dir / run_id
        if not d.is_dir():
            raise Refused(f"unknown run: {run_id}")
        return d

    @contextmanager
    def lock_run(self, run_id: str) -> Iterator[None]:
        d = self.paths.runs_dir / run_id
        d.mkdir(parents=True, exist_ok=True)
        lock_file = d / ".lock"
        with open(lock_file, "a+", encoding="utf-8") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)

    def create_run(self, manifest: dict[str, Any], state: dict[str, Any]) -> Path:
        self.paths.ensure_gitignore()
        rid = state["run_id"]
        rdir = self.paths.runs_dir / rid
        for sub in ("tasks", "executions", "results", "approvals", "artifacts", "plans", "adjudications"):
            (rdir / sub).mkdir(parents=True, exist_ok=True)
        errs = validate_schema(state, load_schema("run"))
        if errs:
            raise Refused("invalid run state: " + "; ".join(errs))
        with self.lock_run(rid):
            atomic_write_json(rdir / "manifest.json", manifest)
            atomic_write_json(rdir / "state.json", state)
        return rdir

    def list_run_ids(self) -> list[str]:
        if not self.paths.runs_dir.is_dir():
            return []
        return sorted(p.name for p in self.paths.runs_dir.iterdir() if p.is_dir() and (p / "state.json").is_file())

    def load_manifest(self, run_id: str) -> dict[str, Any]:
        return read_json(self.run_dir(run_id) / "manifest.json")

    def load_state(self, run_id: str) -> dict[str, Any]:
        return read_json(self.run_dir(run_id) / "state.json")

    def save_state(self, run_id: str, state: dict[str, Any]) -> None:
        errs = validate_schema(state, load_schema("run"))
        if errs:
            raise Refused("invalid run state: " + "; ".join(errs))
        atomic_write_json(self.run_dir(run_id) / "state.json", state)

    def _safe_item_path(self, run_id: str, folder: str, ident: str) -> Path:
        if "/" in ident or "\\" in ident or ident in (".", ".."):
            raise Refused(f"invalid identifier {ident!r}")
        return self.run_dir(run_id) / folder / f"{ident}.json"

    def load_task(self, run_id: str, task_id: str) -> dict[str, Any]:
        p = self._safe_item_path(run_id, "tasks", task_id)
        if not p.is_file():
            raise Refused(f"unknown task: {task_id}")
        return read_json(p)

    def save_task(self, run_id: str, task: dict[str, Any]) -> None:
        errs = validate_schema(task, load_schema("task"))
        if errs:
            raise Refused("invalid task record: " + "; ".join(errs))
        atomic_write_json(self._safe_item_path(run_id, "tasks", task["task_id"]), task)
        state = self.load_state(run_id)
        tasks_list = state.setdefault("tasks", [])
        if task["task_id"] not in tasks_list:
            tasks_list.append(task["task_id"])
            self.save_state(run_id, state)

    def all_tasks(self, run_id: str) -> dict[str, dict[str, Any]]:
        tdir = self.run_dir(run_id) / "tasks"
        if not tdir.is_dir():
            return {}
        return {p.stem: read_json(p) for p in sorted(tdir.glob("*.json"))}

    def load_execution(self, run_id: str, execution_id: str) -> dict[str, Any]:
        p = self._safe_item_path(run_id, "executions", execution_id)
        if not p.is_file():
            raise Refused(f"unknown execution: {execution_id}")
        return read_json(p)

    def save_execution(self, run_id: str, execution: dict[str, Any]) -> None:
        errs = validate_schema(execution, load_schema("execution"))
        if errs:
            raise Refused("invalid execution record: " + "; ".join(errs))
        atomic_write_json(self._safe_item_path(run_id, "executions", execution["execution_id"]), execution)
        state = self.load_state(run_id)
        exec_list = state.setdefault("executions", [])
        if execution["execution_id"] not in exec_list:
            exec_list.append(execution["execution_id"])
            self.save_state(run_id, state)

    def all_executions(self, run_id: str) -> dict[str, dict[str, Any]]:
        edir = self.run_dir(run_id) / "executions"
        if not edir.is_dir():
            return {}
        return {p.stem: read_json(p) for p in sorted(edir.glob("*.json"))}

    def save_approval(self, run_id: str, approval: dict[str, Any]) -> None:
        errs = validate_schema(approval, load_schema("approval"))
        if errs:
            raise Refused("invalid approval record: " + "; ".join(errs))
        atomic_write_json(self._safe_item_path(run_id, "approvals", approval["approval_id"]), approval)
        state = self.load_state(run_id)
        app_list = state.setdefault("approvals", [])
        if approval["approval_id"] not in app_list:
            app_list.append(approval["approval_id"])
            self.save_state(run_id, state)

    def all_approvals(self, run_id: str) -> list[dict[str, Any]]:
        adir = self.run_dir(run_id) / "approvals"
        if not adir.is_dir():
            return []
        return [read_json(p) for p in sorted(adir.glob("*.json"))]

    def save_result(self, run_id: str, execution_id: str, result: dict[str, Any]) -> Path:
        errs = validate_schema(result, load_schema("result"))
        if errs:
            raise Refused("result failed schema validation: " + "; ".join(errs))
        out_p = self._safe_item_path(run_id, "results", execution_id)
        atomic_write_json(out_p, result)
        return out_p

    def load_result(self, run_id: str, execution_id: str) -> dict[str, Any] | None:
        p = self._safe_item_path(run_id, "results", execution_id)
        return read_json(p) if p.is_file() else None

    def save_plan(self, run_id: str, plan: dict[str, Any]) -> Path:
        errs = validate_schema(plan, load_schema("plan"))
        if errs:
            raise Refused("plan failed schema validation: " + "; ".join(errs))
        p = self._safe_item_path(run_id, "plans", plan["plan_id"])
        atomic_write_json(p, plan)
        return p

    def save_adjudication(self, run_id: str, adjudication: dict[str, Any]) -> Path:
        errs = validate_schema(adjudication, load_schema("adjudication"))
        if errs:
            raise Refused("adjudication failed schema validation: " + "; ".join(errs))
        p = self._safe_item_path(run_id, "adjudications", adjudication["adjudication_id"])
        atomic_write_json(p, adjudication)
        return p

    def emit_event(
        self,
        run_id: str,
        event_type: str,
        task_id: str | None = None,
        execution_id: str | None = None,
        **payload: Any,
    ) -> dict[str, Any]:
        ev = {
            "schema_version": SCHEMA_VERSION,
            "event_id": uuid.uuid4().hex[:12],
            "timestamp": now_iso(),
            "run_id": run_id,
            "task_id": task_id,
            "execution_id": execution_id,
            "type": event_type,
            "payload": payload,
        }
        errs = validate_schema(ev, load_schema("event"))
        if errs:
            raise Refused("invalid event: " + "; ".join(errs))
        ev_file = self.run_dir(run_id) / "events.jsonl"
        with open(ev_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(ev, sort_keys=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return ev

    def read_events(self, run_id: str) -> list[dict[str, Any]]:
        ev_file = self.run_dir(run_id) / "events.jsonl"
        if not ev_file.is_file():
            return []
        events: list[dict[str, Any]] = []
        for line in ev_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                events.append(json.loads(line))
        return events


def transition_task_status(
    store: StorageBackend,
    run_id: str,
    task: dict[str, Any],
    new_status: str,
    *,
    reason: str | None = None,
    explicit_reopen: bool = False,
) -> dict[str, Any]:
    old_status = task["status"]
    if old_status == new_status:
        return task
    if explicit_reopen:
        if old_status not in TASK_TERMINAL:
            raise Refused(f"task {task['task_id']} is not in a terminal state ({old_status})")
    elif new_status not in TASK_TRANSITIONS[old_status]:
        raise Refused(f"illegal task transition {old_status} -> {new_status} for {task['task_id']}")
    task["status"] = new_status
    store.save_task(run_id, task)
    store.emit_event(
        run_id,
        "task_reopened" if explicit_reopen else "task_status_changed",
        task_id=task["task_id"],
        old=old_status,
        new=new_status,
        reason=reason,
    )
    return task


def transition_exec_status(
    store: StorageBackend,
    run_id: str,
    execution: dict[str, Any],
    new_status: str,
    *,
    note: str | None = None,
    **fields: Any,
) -> dict[str, Any]:
    old_status = execution["status"]
    if old_status != new_status:
        if new_status not in EXEC_TRANSITIONS[old_status]:
            raise Refused(f"illegal execution transition {old_status} -> {new_status} for {execution['execution_id']}")
        execution["status"] = new_status
        if new_status in TERMINAL_EXEC:
            execution["ended_at"] = execution.get("ended_at") or now_iso()
            if execution.get("started_at") and execution.get("duration_seconds") is None:
                try:
                    from datetime import datetime

                    t0 = datetime.fromisoformat(execution["started_at"])
                    t1 = datetime.fromisoformat(execution["ended_at"])
                    execution["duration_seconds"] = round(max(0.0, (t1 - t0).total_seconds()), 3)
                except Exception:
                    pass
    execution.update(fields)
    store.save_execution(run_id, execution)
    store.emit_event(
        run_id,
        "status_changed",
        task_id=execution["task_id"],
        execution_id=execution["execution_id"],
        old=old_status,
        new=new_status,
        note=note,
    )
    return execution
