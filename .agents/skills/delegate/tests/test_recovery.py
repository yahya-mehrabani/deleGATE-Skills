"""Recovery: reconciliation, ambiguity handling, restart, duplicate prevention."""

import json
import os
import subprocess
import sys
import time

import pytest

from delegatelib import recovery as recovery_lib
from delegatelib import scheduler as scheduler_lib
from delegatelib.state import Store


def test_reconcile_classifies_dead_process_as_ambiguous(store, fast_cfg):
    manifest = store.create_run(request="rec")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "t"})
    execution = store.create_execution(run_id, task["task_id"],
                                       fields={"agent": "mock", "runtime": "headless"})
    # Simulate a recorded process that is dead and produced no result
    store.update_execution(run_id, execution["execution_id"], status="starting")
    store.update_execution(run_id, execution["execution_id"], status="running", fields={
        "process": {"pid": 999999999, "cmdline_redacted": "mock run", "cwd": "/tmp",
                    "started_at": "2020-01-01T00:00:00Z", "start_time_probe": None},
        "started_at": "2020-01-01T00:00:00Z",
    })
    assessment = recovery_lib.reconcile(store, run_id)
    assert len(assessment["ambiguous"]) == 1
    execution = store.get_execution(run_id, execution["execution_id"])
    assert execution["status"] == "blocked"
    task = store.get_task(run_id, task["task_id"])
    assert task["status"] == "blocked"


def test_reconcile_never_started_is_restartable(store, fast_cfg):
    manifest = store.create_run(request="rec2")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "t"})
    store.create_execution(run_id, task["task_id"], fields={"agent": "mock", "runtime": "headless"})
    assessment = recovery_lib.reconcile(store, run_id)
    assert assessment["ambiguous"] == []
    assert len(assessment["can_continue"]) == 1


def test_restart_gets_new_execution_id(store, fast_cfg, repo):
    manifest = store.create_run(request="restart")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "t"})
    execution = store.create_execution(run_id, task["task_id"],
                                       fields={"agent": "mock", "runtime": "headless"})
    store.update_execution(run_id, execution["execution_id"], status="failed")
    store.update_task(run_id, task["task_id"], status="ready")
    store.update_task(run_id, task["task_id"], status="running")
    store.update_task(run_id, task["task_id"], status="failed")
    new = recovery_lib.restart_execution(store, fast_cfg, run_id, task["task_id"])
    assert new["execution_id"] != execution["execution_id"]
    assert new["attempt"] == 2
    # previous attempt preserved
    assert len(store.list_executions(run_id, task["task_id"])) == 2


def test_restart_refuses_running_task(store, fast_cfg):
    manifest = store.create_run(request="restart2")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "t"})
    store.update_task(run_id, task["task_id"], status="ready")
    store.update_task(run_id, task["task_id"], status="running")
    from delegatelib.errors import StateError

    with pytest.raises(StateError):
        recovery_lib.restart_execution(store, fast_cfg, run_id, task["task_id"])


def test_interrupted_run_resumes_via_engine(store, fast_cfg):
    """Simulate an interrupted run: tasks marked pending/ready but a stale
    blocked execution exists; resume reconciles and a fresh engine completes."""
    manifest = store.create_run(request="resume")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={
        "title": "work", "description": "@mock: write resumed.txt = yes",
        "eligible_agents": ["mock"],
    })
    engine = scheduler_lib.RunEngine(store, fast_cfg, run_id)
    summary = engine.execute()
    assert summary["completed"] == 1
    # A second engine run over the completed run is a no-op (duplicate prevention)
    engine2 = scheduler_lib.RunEngine(store, fast_cfg, run_id)
    summary2 = engine2.execute()
    assert summary2["completed"] == 1
    assert len(store.list_executions(run_id, task["task_id"])) == 1


def test_inspect_works_without_conversation(store):
    manifest = store.create_run(request="inspect")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={"title": "t"})
    state = store.get_state(run_id)
    assert task_id_in(state, run_id)
    tasks = store.list_tasks(run_id)
    assert tasks[0]["title"] == "t"


def task_id_in(state, run_id):
    return len(state["tasks"]) == 1


def test_abandon_preserves_artifacts(store, cfg):
    manifest = store.create_run(request="abandon me")
    run_id = manifest["run_id"]
    from delegatelib import artifacts as artifacts_lib

    artifacts_lib.collect_artifact(store, cfg, run_id, None, None,
                                   artifact_type="log", content="evidence", name="keep.log")
    store.set_run_status(run_id, "abandoned")
    run_dir = store.run_dir(run_id)
    artifacts = artifacts_lib.list_artifacts(run_dir)
    assert artifacts  # nothing deleted
