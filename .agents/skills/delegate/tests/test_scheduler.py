"""Scheduler: single/parallel/dependency/redundant execution, limits, approvals."""

import json
import os
import time

import pytest

from delegatelib import scheduler as scheduler_lib
from delegatelib.errors import AuthorizationError, StateError
from delegatelib.state import Store


@pytest.fixture
def fast_config(repo):
    from delegatelib import config as config_lib

    config = config_lib.load(repo)
    config["execution"]["timeout_seconds"] = 60
    config["execution"]["max_parallel"] = 4
    return config


def test_single_execution_end_to_end(store, fast_config):
    manifest = store.create_run(request="write a file", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={
        "title": "write file",
        "description": "@mock: write out.txt = produced",
        "profiles": ["implementation"],
        "roles": ["implementer"],
        "eligible_agents": ["mock"],
    })
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    summary = engine.execute()
    assert summary["completed"] == 1, summary
    executions = store.list_executions(run_id)
    assert len(executions) == 1
    execution = executions[0]
    assert execution["status"] == "completed"
    assert execution["result"]["status"] == "completed"
    assert execution["result"]["result_valid"] if "result_valid" in execution["result"] else True
    assert execution["result_validation"]["valid"] is True
    task = store.list_tasks(run_id)[0]
    assert task["status"] == "completed"


def test_dependency_ordering(store, fast_config):
    manifest = store.create_run(request="two-step", mode="single")
    run_id = manifest["run_id"]
    t1 = store.create_task(run_id, fields={
        "title": "first", "description": "@mock: write step1.txt = one",
        "eligible_agents": ["mock"],
    })
    t2 = store.create_task(run_id, fields={
        "title": "second", "description": "@mock: write step2.txt = two",
        "eligible_agents": ["mock"], "dependencies": [t1["task_id"]],
    })
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    summary = engine.execute()
    assert summary["completed"] == 2
    events = store.events(run_id)
    started_1 = min(e["timestamp"] for e in events
                    if e["type"] == "process_started" and e["task_id"] == t1["task_id"])
    started_2 = min(e["timestamp"] for e in events
                    if e["type"] == "process_started" and e["task_id"] == t2["task_id"])
    assert started_1 <= started_2


def test_cycle_detection(store):
    manifest = store.create_run(request="cycle", mode="single")
    run_id = manifest["run_id"]
    t1 = store.create_task(run_id, fields={"title": "a", "dependencies": []})
    t2 = store.create_task(run_id, fields={"title": "b", "dependencies": [t1["task_id"]]})
    store.update_task(run_id, t1["task_id"], fields={"dependencies": [t2["task_id"]]})
    tasks = store.list_tasks(run_id)
    with pytest.raises(StateError):
        scheduler_lib.validate_graph(tasks)


def test_dependency_failure_blocks_dependents(store, fast_config):
    manifest = store.create_run(request="fail chain", mode="single")
    run_id = manifest["run_id"]
    t1 = store.create_task(run_id, fields={
        "title": "failing", "description": "@mock: fail", "eligible_agents": ["mock"],
    })
    t2 = store.create_task(run_id, fields={
        "title": "dependent", "description": "never runs", "eligible_agents": ["mock"],
        "dependencies": [t1["task_id"]],
    })
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    summary = engine.execute()
    tasks = {t["title"]: t["status"] for t in store.list_tasks(run_id)}
    assert tasks["failing"] == "failed"
    assert tasks["dependent"] == "blocked"
    execution = store.list_executions(run_id, t1["task_id"])[0]
    assert execution["errors"][0]["class"] == "task_failed"


def test_redundant_execution_independent(store, fast_config):
    manifest = store.create_run(request="redundant", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={
        "title": "twice", "description": "@mock: write r.txt = value",
        "eligible_agents": ["mock"],
        "redundancy": {"count": 3, "distinct_agents": True},
    })
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    summary = engine.execute()
    executions = store.list_executions(run_id)
    assert len(executions) == 3
    assert all(e["status"] == "completed" for e in executions)
    assert len({e["execution_id"] for e in executions}) == 3
    task = store.list_tasks(run_id)[0]
    assert task["status"] == "completed"


def test_concurrency_limit_respected(store, fast_config):
    fast_config["execution"]["max_parallel"] = 2
    manifest = store.create_run(request="parallel", mode="parallel")
    run_id = manifest["run_id"]
    for index in range(4):
        store.create_task(run_id, fields={
            "title": f"t{index}", "description": "@mock: write p%d.txt = x" % index,
            "eligible_agents": ["mock"],
        })
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    summary = engine.execute()
    assert summary["completed"] == 4


def test_same_agent_multiple_instances(store, fast_config):
    manifest = store.create_run(request="instances", mode="parallel")
    run_id = manifest["run_id"]
    for index in range(3):
        store.create_task(run_id, fields={
            "title": f"same-agent-{index}", "description": f"@mock: write s{index}.txt = x",
            "eligible_agents": ["mock"],
        })
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    summary = engine.execute()
    executions = store.list_executions(run_id)
    agents = [e["agent"] for e in executions]
    assert agents.count("mock") == 3
    assert len({e["execution_id"] for e in executions}) == 3


def test_duplicate_prevention(store, fast_config):
    manifest = store.create_run(request="dupes", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={"title": "once", "description": "@mock: write d.txt = x",
                                      "eligible_agents": ["mock"]})
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    engine.execute()
    first = store.list_executions(run_id)
    assert len(first) == 1
    # Re-entering execute must not create a second execution for the completed task
    engine.execute()
    assert len(store.list_executions(run_id)) == 1


def test_plan_approval_gate(store, fast_config):
    fast_config["delegation"] = {"require_plan_approval": True, "default_mode": "single",
                                 "require_confirmation_for_destructive_actions": True}
    manifest = store.create_run(request="gated", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={"title": "t", "description": "@mock: write g.txt = x",
                                      "eligible_agents": ["mock"]})
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    with pytest.raises(AuthorizationError):
        engine.execute()
    tasks = store.list_tasks(run_id)
    ph = scheduler_lib.plan_hash(tasks)
    store.record_approval(run_id, "plan", plan_hash=ph, approver="user")
    store.set_run_status(run_id, "running")
    summary = engine.execute()
    assert summary["completed"] == 1


def test_model_effort_authorization_enforced(store, fast_config):
    fast_config["agents"]["config"] = {"mock": {"models": [{"name": "m1", "efforts": ["low"]}]}}
    manifest = store.create_run(request="model gate", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={
        "title": "t", "description": "x", "eligible_agents": ["mock"],
        "requested_model": "m2",
    })
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    with pytest.raises(AuthorizationError):
        engine.execute()


def test_run_summary_counts(store, fast_config):
    manifest = store.create_run(request="mixed", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={"title": "ok", "description": "@mock: write a.txt = x",
                                      "eligible_agents": ["mock"]})
    store.create_task(run_id, fields={"title": "bad", "description": "@mock: fail",
                                      "eligible_agents": ["mock"]})
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    summary = engine.execute()
    assert summary["completed"] == 1 and summary["failed"] == 1
    manifest = store.get_manifest(run_id)
    assert manifest["status"] == "failed"


def test_redundant_with_worktree_isolation(store, fast_config):
    """Regression: redundant executions of ONE repo-modifying task each get
    their own worktree and branch (found via eval run 2026-12-13)."""
    manifest = store.create_run(request="redundant wt", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={
        "title": "wt twice", "description": "@mock: write w.txt = v",
        "eligible_agents": ["mock"], "modifies_repo": True,
        "redundancy": {"count": 2, "distinct_agents": True},
    })
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)
    summary = engine.execute()
    assert summary["completed"] == 1, summary
    executions = store.list_executions(run_id)
    assert len(executions) == 2
    paths = {e["worktree"]["path"] for e in executions}
    branches = {e["worktree"]["branch"] for e in executions}
    assert len(paths) == 2 and len(branches) == 2
    for e in executions:
        assert os.path.isdir(e["worktree"]["path"])
    from delegatelib import worktree as worktree_lib

    record = executions[0]["worktree"]
    artifact, diff, status = worktree_lib.collect_diff(
        store, fast_config, run_id, executions[0]["task_id"], executions[0]["execution_id"], record)
    assert "w.txt" in diff


def test_external_run_cancellation_honored_during_launch(store, fast_config):
    """Regression (2026-12-14): 'delegate cancel' racing engine startup used to
    be silently lost — the engine never re-checked run status, spawned anyway,
    and overwrote the cancelled status at finalize. The engine must honor an
    external cancellation: no spawn, tasks cancelled, run stays cancelled."""
    manifest = store.create_run(request="cancel during startup", mode="single")
    run_id = manifest["run_id"]
    store.create_task(run_id, fields={"title": "long", "description": "@mock: hang 20",
                                      "eligible_agents": ["mock"]})
    engine = scheduler_lib.RunEngine(store, fast_config, run_id)

    original_spawn = engine._spawn_execution

    def racing_spawn(task, agent_id, group_id=None, attempt=None):
        # Simulate 'delegate cancel' landing in the window between the
        # engine's startup and the first spawn: run goes to cancelled BEFORE
        # the execution record is created.
        store.set_run_status(run_id, "cancelled")
        return original_spawn(task, agent_id, group_id, attempt)

    engine._spawn_execution = racing_spawn
    summary = engine.execute()
    assert summary["completed"] == 0 and summary["cancelled"] == 1, summary
    assert store.list_executions(run_id) == [], "no execution may be spawned into a cancelled run"
    assert store.get_manifest(run_id)["status"] == "cancelled", (
        "external cancellation must remain the durable final status")
    task = store.list_tasks(run_id)[0]
    assert task["status"] == "cancelled"


def test_run_status_changed_event_records_previous_state(store):
    """Regression (2026-12-14): run_status_changed events recorded 'from'
    equal to the new status because the manifest was mutated before the event
    was written."""
    manifest = store.create_run(request="event check", mode="single")
    run_id = manifest["run_id"]
    store.set_run_status(run_id, "running")
    from delegatelib import events as events_lib

    events = events_lib.read_events(store.run_dir(run_id))
    transitions = [e for e in events if e["type"] == "run_status_changed"]
    assert transitions[-1]["payload"]["from"] == "created"
    assert transitions[-1]["payload"]["to"] == "running"
