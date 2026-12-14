"""Independent verification (spec §12.2-12.3).

Runs the task's declared verification commands in the task's working
directory (worktree or repo root) as the ORCHESTRATOR — not as the agent —
and records the outcome as evidence with origin 'orchestrator' or
'external_tool'. Evidence produced only by the implementing agent is always
labeled 'implementing_agent' and treated with caution.
"""

import subprocess
import time

from . import artifacts as artifacts_lib
from . import events as events_lib
from .errors import UsageError


def run_verification(store, config, run_id, task_id):
    run_dir = store.require_run_dir(run_id)
    task = store.get_task(run_id, task_id)
    verification = task.get("verification") or {}
    commands = verification.get("commands") or []
    if not commands:
        raise UsageError(
            f"task {task_id} declares no verification commands; independent verification "
            "cannot run — mark verification.required=false explicitly or add commands"
        )

    worktree = _task_worktree(store, run_id, task_id)
    cwd = worktree["path"] if worktree else store.repo_root
    results = []
    all_passed = True
    for command in commands:
        name = command.get("name", "verification")
        argv = command.get("command")
        if isinstance(argv, str):
            argv = ["/bin/sh", "-c", argv]
        if not isinstance(argv, list) or not argv:
            raise UsageError(f"verification command {name!r} must be a string or argv list")
        started = time.monotonic()
        try:
            completed = subprocess.run(
                argv, cwd=cwd, capture_output=True, text=True, timeout=command.get("timeout_seconds", 600)
            )
            exit_code = completed.returncode
            stdout, stderr = completed.stdout or "", completed.stderr or ""
        except subprocess.TimeoutExpired as exc:
            exit_code = 124
            stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            stderr = f"verification command timed out after {command.get('timeout_seconds', 600)}s"
        duration = round(time.monotonic() - started, 3)
        passed = exit_code == 0
        all_passed = all_passed and passed
        artifact = artifacts_lib.collect_artifact(
            store, config, run_id, task_id, execution_id=None,
            artifact_type="test_report" if passed else "build_report",
            content=f"$ {' '.join(argv)}\n\n--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}\n--- exit: {exit_code} ---\n",
            name=f"verification-{_slug(name)}.log",
            trust="orchestrator_verified",
        )
        results.append({
            "name": name,
            "command": argv,
            "exit_code": exit_code,
            "passed": passed,
            "duration_seconds": duration,
            "evidence": {
                "type": "test" if passed else "build",
                "description": f"verification '{name}' {'passed' if passed else 'FAILED'} (exit {exit_code})",
                "origin": "orchestrator",
                "source": "delegate-orchestrator",
                "artifact": artifact["path"],
            },
        })

    status = "passed" if all_passed else "failed"
    evidence_records = [r["evidence"] for r in results]
    task = store.update_task(
        run_id, task_id,
        fields={"verification_status": status, "verification_results": results},
        event="verification_completed",
        event_payload={"status": status},
    )
    events_lib.append_event(run_dir, run_id, "verification_completed",
                            {"status": status, "commands": len(results)}, task_id=task_id)
    return {"status": status, "results": results, "evidence": evidence_records, "cwd": cwd}


def _task_worktree(store, run_id, task_id):
    for execution in store.list_executions(run_id, task_id):
        if execution.get("worktree") and execution["worktree"].get("path"):
            return execution["worktree"]
    return None


def _slug(name):
    return "".join(ch if ch.isalnum() else "-" for ch in name.lower()).strip("-")[:60]
