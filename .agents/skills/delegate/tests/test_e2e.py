"""End-to-end: request -> run -> tasks -> execute -> verify -> adjudicate -> integrate -> report."""

import json
import os
import subprocess

import pytest

from conftest import run_cli


def test_full_single_agent_flow_with_worktree_and_verification(repo):
    run_id = run_cli(["create-run", "--request",
                      "Add a marker file via an isolated agent and verify it",
                      "--mode", "single"], repo)["run_id"]

    task = run_cli([
        "add-task", "--run", run_id,
        "--title", "create marker",
        "--description", "@mock: write marker.txt = end to end marker",
        "--role", "implementer", "--profile", "implementation",
        "--agent", "mock", "--modifies-repo",
        "--verification-cmd", "marker-exists=test -f marker.txt",
    ], repo)
    task_id = task["task_id"]

    plan = run_cli(["plan", "--run", run_id], repo)
    assert plan["plan_hash"] and plan["risk_classification"]["level"] in ("low", "medium")
    run_cli(["approve", "--run", run_id, "--operation", "plan", "--approver", "user"], repo)

    summary = run_cli(["execute", "--run", run_id], repo)["summary"]
    assert summary["completed"] == 1, summary

    # Independent verification
    verification = run_cli(["verify", "--run", run_id, "--task", task_id], repo)
    assert verification["verification_status"] == "passed"

    results = run_cli(["collect-results", "--run", run_id], repo)["results"]
    assert results[0]["result_valid"] is True
    assert results[0]["result_status"] == "completed"

    # Integration is destructive-policy gated. The mock agent's change is
    # uncommitted, so the patch strategy applies the collected diff.
    run_cli(["integrate", "--run", run_id, "--task", task_id, "--strategy", "merge"],
            repo, expect_code=6)
    run_cli(["approve", "--run", run_id, "--operation", f"destructive:integrate:{task_id}",
             "--approver", "user", "--note", "confirmed"], repo)
    outcome = run_cli(["integrate", "--run", run_id, "--task", task_id, "--strategy", "patch"], repo)
    assert outcome["integration"]["status"] in ("applied_to_index_free_worktree", "integrated")
    assert os.path.exists(os.path.join(repo, "marker.txt"))

    report = run_cli(["report", "--run", run_id], repo)
    assert report["run"]["status"] == "completed"
    assert report["verification"][0]["status"] == "passed"
    artifact_paths = [a["path"] for a in report["artifacts"]]
    assert any("patch" in p or ".patch" in p for p in artifact_paths)

    status = run_cli(["status", "--run", run_id], repo)
    assert status["manifest"]["status"] == "completed"


def test_e2e_redundant_flow_with_adjudication(repo):
    run_id = run_cli(["create-run", "--request", "independent opinions", "--mode", "single"], repo)["run_id"]
    task = run_cli([
        "add-task", "--run", run_id, "--title", "double check",
        "--description", "@mock: write opinion.txt = my independent opinion",
        "--agent", "mock", "--redundancy", "2",
    ], repo)["task_id"]
    summary = run_cli(["execute", "--run", run_id], repo)["summary"]
    assert summary["completed"] == 1
    comparison = run_cli(["adjudicate", "--run", run_id, "--task", task], repo)
    assert comparison["independent_results"] == 2
    assert len(comparison["comparison"]) == 2
    winner = comparison["comparison"][0]["execution_id"]
    decision = run_cli(["adjudicate", "--run", run_id, "--task", task,
                        "--winner", winner, "--rationale", "evidence evaluated: reproducible"], repo)
    assert decision["adjudication"]["winner"] == winner


def test_e2e_timeout_preserves_outputs(repo):
    run_id = run_cli(["create-run", "--request", "timeout test"], repo)["run_id"]
    run_cli(["add-task", "--run", run_id, "--title", "hangs", "--description", "@mock: hang 25",
             "--agent", "mock", "--timeout-seconds", "3"], repo)
    summary = run_cli(["execute", "--run", run_id], repo)["summary"]
    assert summary["failed"] == 1
    executions = run_cli(["inspect", "--run", run_id], repo)["executions"]
    assert executions[0]["status"] == "timed_out"
    events = run_cli(["events", "--run", run_id], repo)["events"]
    assert any(e["type"] == "execution_timed_out" for e in events)


def test_e2e_cancellation(repo):
    run_id = run_cli(["create-run", "--request", "cancel me"], repo)["run_id"]
    run_cli(["add-task", "--run", run_id, "--title", "long", "--description", "@mock: hang 20",
             "--agent", "mock"], repo)
    import threading
    import time

    outcomes = {}

    def runner():
        try:
            outcomes["summary"] = run_cli(["execute", "--run", run_id], repo)["summary"]
        except Exception as exc:  # noqa
            outcomes["error"] = str(exc)

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    # Wait for the execution to actually be active instead of guessing a fixed
    # delay: the intent is "cancel while running", and engine startup time
    # varies by host (a fixed sleep raced engine startup on slower hosts).
    deadline = time.monotonic() + 30
    active_seen = False
    while time.monotonic() < deadline:
        executions = run_cli(["inspect", "--run", run_id], repo)["executions"]
        if any(e["status"] not in ("completed", "failed", "timed_out", "cancelled") for e in executions):
            active_seen = True
            break
        if "error" in outcomes or "summary" in outcomes:
            break
        time.sleep(0.1)
    assert active_seen, f"execution never became active; outcomes={outcomes}"
    cancelled = run_cli(["cancel", "--run", run_id, "--reason", "user asked"], repo)
    assert cancelled["cancelled"], "expected at least one cancellation record"
    assert cancelled["cancelled"][0]["cancellation"]["requested"] is True
    thread.join(timeout=30)
    executions = run_cli(["inspect", "--run", run_id], repo)["executions"]
    assert executions[0]["status"] in ("cancelled", "completed")


def test_e2e_blocked_on_dependency_failure(repo):
    run_id = run_cli(["create-run", "--request", "chain with failure"], repo)["run_id"]
    t1 = run_cli(["add-task", "--run", run_id, "--title", "fails", "--description", "@mock: crash",
                  "--agent", "mock"], repo)["task_id"]
    t2 = run_cli(["add-task", "--run", run_id, "--title", "after", "--description", "x",
                  "--agent", "mock", "--depends", t1], repo)["task_id"]
    summary = run_cli(["execute", "--run", run_id], repo)["summary"]
    assert summary["failed"] >= 1 and summary["blocked"] == 1
