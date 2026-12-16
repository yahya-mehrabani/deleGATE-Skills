"""Run report generation purely from durable persistent state."""

from __future__ import annotations

from typing import Any

from .storage import StorageBackend


def build_run_report(store: StorageBackend, run_id: str) -> dict[str, Any]:
    manifest = store.load_manifest(run_id)
    state = store.load_state(run_id)
    tasks = store.all_tasks(run_id)
    execs = store.all_executions(run_id)
    approvals = store.all_approvals(run_id)

    plans_dir = store.run_dir(run_id) / "plans"
    plans = [p.stem for p in sorted(plans_dir.glob("*.json"))] if plans_dir.is_dir() else []
    adj_dir = store.run_dir(run_id) / "adjudications"
    adjudications = [p.stem for p in sorted(adj_dir.glob("*.json"))] if adj_dir.is_dir() else []

    completed = [tid for tid, t in tasks.items() if t["status"] == "completed"]
    failed = [tid for tid, t in tasks.items() if t["status"] == "failed"]
    blocked = [tid for tid, t in tasks.items() if t["status"] == "blocked"]
    cancelled = [tid for tid, t in tasks.items() if t["status"] == "cancelled"]

    reported_usage = [
        {
            "execution_id": eid,
            "agent": e["agent_id"],
            "usage": e["usage"],
        }
        for eid, e in execs.items()
        if (e.get("usage") or {}).get("reported")
    ]

    artifacts: list[dict[str, Any]] = []
    for t in tasks.values():
        for a in t.get("artifacts", []):
            if isinstance(a, dict):
                artifacts.append(a)

    return {
        "run_id": run_id,
        "status": state["status"],
        "request": manifest["request"],
        "created_at": state["created_at"],
        "completed_at": state.get("completed_at"),
        "parent_run_id": state.get("parent_run_id"),
        "plans": plans,
        "task_graph": [
            {
                "task_id": tid,
                "role": t["role"],
                "profile": t["profile"],
                "depends": t["depends"],
                "status": t["status"],
                "blocked_reason": t.get("blocked_reason"),
                "verification_status": t["verification"]["status"],
                "evidence_count": len(t["verification"]["evidence"]),
                "executions": t["executions"],
            }
            for tid, t in tasks.items()
        ],
        "executions": [
            {
                "execution_id": eid,
                "task_id": e["task_id"],
                "agent": e["agent_id"],
                "adapter_version": e.get("adapter_version"),
                "cli_version": e.get("cli_version"),
                "runtime": e["runtime"],
                "model": e.get("model"),
                "effort": e.get("effort"),
                "selection_reason": e.get("selection_reason"),
                "status": e["status"],
                "exit_code": e.get("exit_code"),
                "duration_seconds": e.get("duration_seconds"),
                "worktree": (e.get("worktree") or {}).get("path"),
                "integration": e.get("integration"),
                "failure_category": e.get("failure_category"),
                "result": e.get("result"),
            }
            for eid, e in execs.items()
        ],
        "summary_counts": {
            "total_tasks": len(tasks),
            "completed": completed,
            "failed": failed,
            "blocked": blocked,
            "cancelled": cancelled,
        },
        "approvals": approvals,
        "adjudications": adjudications,
        "artifacts": artifacts,
        "resource_usage": {
            "reported_executions": reported_usage,
            "note": (
                "Only provider-reported usage is included; uninstrumented executions are omitted rather than estimated."
            ),
        },
    }
