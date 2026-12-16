"""Run report assembly from durable state only."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
from .util import utc_now, write_json_file


def build_report(store, run_id: str) -> dict[str, Any]:
    manifest = store.get_manifest(run_id)
    state = store.get_run(run_id)
    tasks = store.list_tasks(run_id)
    executions = store.list_executions(run_id)
    plan_path = store.run_dir(run_id) / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else None
    results = []
    verifications = []
    artifacts = []
    approvals = []
    for execution in executions:
        result_path = store.run_dir(run_id) / "results" / f"{execution['execution_id']}.json"
        verification_path = store.run_dir(run_id) / "verifications" / f"{execution['execution_id']}.json"
        if result_path.is_file(): results.append(json.loads(result_path.read_text(encoding="utf-8")))
        if verification_path.is_file(): verifications.append(json.loads(verification_path.read_text(encoding="utf-8")))
        artifacts.extend(execution.get("artifacts", []))
    for approval_id in state.get("approval_ids", []):
        p = store.run_dir(run_id) / "approvals" / f"{approval_id}.json"
        if p.is_file(): approvals.append(json.loads(p.read_text(encoding="utf-8")))
    report = {
        "schema_version": "1.0", "generated_at": utc_now(), "run_id": run_id,
        "original_request": manifest.get("request"), "parent_run_id": manifest.get("parent_run_id"),
        "run_status": state.get("status"), "plan": plan,
        "task_graph": [{"task_id": t["task_id"], "description": t["description"], "dependencies": t.get("dependencies", []),
                        "status": t["status"], "accepted": t.get("accepted", False), "verification_status": t.get("verification_status")} for t in tasks],
        "completed_tasks": [t["task_id"] for t in tasks if t["status"] == "completed"],
        "failed_tasks": [t["task_id"] for t in tasks if t["status"] == "failed"],
        "blocked_tasks": [t["task_id"] for t in tasks if t["status"] == "blocked"],
        "agent_assignments": [{"execution_id": e["execution_id"], "task_id": e["task_id"], "agent": e["agent"], "runtime": e["runtime"], "role": e["role"], "profile": e["profile"],
                               "requested_model": e.get("requested_model"), "effective_model": e.get("effective_model"),
                               "requested_effort": e.get("requested_effort"), "effective_effort": e.get("effective_effort"), "status": e["status"]} for e in executions],
        "results": results, "verification": verifications, "artifacts": artifacts, "approvals": approvals,
        "events": store.read_events(run_id), "resource_usage": {"cost": "unknown", "execution_count": len(executions)},
        "summary": state.get("summary"),
        "limitations": ["Process resource usage and provider cost are not measured unless a provider supplies reliable data", "Agent-reported completion is not independent verification"],
    }
    path = store.run_dir(run_id) / "report.json"
    write_json_file(path, report)
    return report
