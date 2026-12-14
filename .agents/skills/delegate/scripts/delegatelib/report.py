"""Final run report (spec §17): full traceability without conversation context."""

import os
import time


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def build_report(store, run_id):
    run_dir = store.require_run_dir(run_id)
    manifest = store.get_manifest(run_id)
    tasks = store.list_tasks(run_id)
    executions = store.list_executions(run_id)
    approvals = store.list_approvals(run_id)
    events = store.events(run_id)

    report = {
        "generated_at": _now(),
        "run": manifest,
        "request": manifest.get("request"),
        "plan": {
            "task_count": len(tasks),
            "tasks": [
                {
                    "task_id": t["task_id"],
                    "title": t.get("title"),
                    "profiles": t.get("profiles"),
                    "roles": t.get("roles"),
                    "dependencies": t.get("dependencies"),
                    "isolation": t.get("isolation"),
                    "status": t["status"],
                    "verification_status": t.get("verification_status"),
                }
                for t in tasks
            ],
        },
        "agent_assignments": [
            {"execution_id": e["execution_id"], "task_id": e["task_id"], "agent": e["agent"],
             "runtime": e["runtime"], "model": {"requested": e.get("requested_model"), "effective": e.get("effective_model")},
             "effort": {"requested": e.get("requested_effort"), "effective": e.get("effective_effort")},
             "status": e["status"], "duration_seconds": e.get("duration_seconds"),
             "exit_code": (e.get("process") or {}).get("exit_code"),
             "adapter_version": e.get("adapter_version"), "cli_version": e.get("cli_version")}
            for e in executions
        ],
        "completed_tasks": [t["task_id"] for t in tasks if t["status"] == "completed"],
        "failed_or_blocked": [
            {"task_id": t["task_id"], "status": t["status"],
             "failure": t.get("failure"), "blocked_reason": t.get("blocked_reason")}
            for t in tasks if t["status"] in ("failed", "blocked", "cancelled")
        ],
        "verification": [
            {"task_id": t["task_id"], "status": t.get("verification_status"),
             "commands": [r.get("name") for r in (t.get("verification_results") or [])]}
            for t in tasks if (t.get("verification_results") or [])
        ],
        "integration": [
            {"task_id": t["task_id"], "integration": t.get("integration")}
            for t in tasks if t.get("integration")
        ],
        "approvals": [
            {"approval_id": a["approval_id"], "operation": a["operation"],
             "plan_hash": a.get("plan_hash"), "granted": a.get("granted"), "approver": a.get("approver")}
            for a in approvals
        ],
        "artifacts": _collect_artifacts(run_dir),
        "event_count": len(events),
        "resource_usage": _resource_usage(executions),
    }
    return report


def _collect_artifacts(run_dir):
    from .atomicio import read_jsonl

    records = []
    artifacts_dir = os.path.join(run_dir, "artifacts")
    for dirpath, _dirs, files in os.walk(artifacts_dir):
        for file_name in files:
            if file_name.endswith(".meta.json"):
                try:
                    from .atomicio import read_json

                    records.append(read_json(os.path.join(dirpath, file_name)))
                except Exception:
                    continue
    return records


def _resource_usage(executions):
    usage = {"total_duration_seconds": 0.0, "by_agent": {}, "note": "cost data unavailable: "
             "no provider usage data was collected; estimates are never presented as actual cost"}
    for execution in executions:
        duration = execution.get("duration_seconds") or 0
        agent = execution.get("agent")
        usage["total_duration_seconds"] = round(usage["total_duration_seconds"] + duration, 3)
        entry = usage["by_agent"].setdefault(agent, {"executions": 0, "duration_seconds": 0.0})
        entry["executions"] += 1
        entry["duration_seconds"] = round(entry["duration_seconds"] + duration, 3)
    return usage


def render_markdown(report):
    lines = [f"# Delegate Run Report — {report['run']['run_id']}", ""]
    lines.append(f"- Generated: {report['generated_at']}")
    lines.append(f"- Status: {report['run']['status']}")
    lines.append(f"- Request: {(report.get('request') or '')[:400]}")
    if report["run"].get("parent_run_id"):
        lines.append(f"- Parent run: {report['run']['parent_run_id']} (nesting depth {report['run'].get('nesting_depth', 0)})")
    lines.append("")
    lines.append("## Task graph")
    for task in report["plan"]["tasks"]:
        deps = f" (after {', '.join(task['dependencies'])})" if task["dependencies"] else ""
        lines.append(f"- {task['task_id']}: {task['title']} — {task['status']}, "
                     f"verification: {task['verification_status']}{deps}")
    lines.append("")
    lines.append("## Agent assignments")
    for assignment in report["agent_assignments"]:
        model = assignment["model"]
        effort = assignment["effort"]
        lines.append(
            f"- {assignment['execution_id']} ({assignment['agent']} via {assignment['runtime']}, "
            f"status {assignment['status']}, {assignment['duration_seconds'] if assignment['duration_seconds'] is not None else 'n/a'}s): "
            f"model {model.get('requested')!r} -> {model.get('effective')!r}, "
            f"effort {effort.get('requested')!r} -> {effort.get('effective')!r}"
        )
    if report["failed_or_blocked"]:
        lines.append("")
        lines.append("## Failed or blocked")
        for item in report["failed_or_blocked"]:
            reason = item.get("failure") or item.get("blocked_reason")
            lines.append(f"- {item['task_id']}: {item['status']} — {reason}")
    if report["verification"]:
        lines.append("")
        lines.append("## Verification")
        for item in report["verification"]:
            lines.append(f"- {item['task_id']}: {item['status']} ({', '.join(item['commands'])})")
    if report["integration"]:
        lines.append("")
        lines.append("## Integration")
        for item in report["integration"]:
            lines.append(f"- {item['task_id']}: {item['integration']}")
    if report["artifacts"]:
        lines.append("")
        lines.append("## Artifacts")
        for artifact in report["artifacts"]:
            lines.append(f"- {artifact['path']} ({artifact['type']}, {artifact['size']} bytes, "
                         f"trust: {artifact['trust']}, sha256 {artifact['sha256'][:12]}…)")
    lines.append("")
    lines.append(f"## Resource usage")
    usage = report["resource_usage"]
    lines.append(f"- Total execution time: {usage['total_duration_seconds']}s")
    for agent, entry in usage["by_agent"].items():
        lines.append(f"- {agent}: {entry['executions']} execution(s), {entry['duration_seconds']}s")
    lines.append(f"- {usage['note']}")
    return "\n".join(lines)
