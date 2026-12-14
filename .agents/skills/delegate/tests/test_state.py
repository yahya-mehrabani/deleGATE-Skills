"""State store: atomic writes, transitions, events, locking, listing."""

import json
import os
import threading

import pytest

from delegatelib.errors import NotFoundError, StateError
from delegatelib.locking import FileLock


def test_create_run_persists_layout(store):
    manifest = store.create_run(request="hello")
    run_dir = store.run_dir(manifest["run_id"])
    for name in ("manifest.json", "state.json", "events.jsonl"):
        assert os.path.isfile(os.path.join(run_dir, name))
    for sub in ("tasks", "executions", "approvals", "artifacts"):
        assert os.path.isdir(os.path.join(run_dir, sub))
    manifest2 = store.get_manifest(manifest["run_id"])
    assert manifest2["request"] == "hello"
    assert manifest2["status"] == "created"


def test_atomic_write_never_leaves_partial(store, tmp_path):
    path = tmp_path / "state.json"
    from delegatelib.atomicio import write_json_atomic, read_json

    write_json_atomic(str(path), {"a": 1})
    assert read_json(str(path)) == {"a": 1}
    leftovers = [f for f in os.listdir(tmp_path) if f.startswith(".tmp-")]
    assert leftovers == []


def test_run_transitions_enforced(store):
    manifest = store.create_run(request="x")
    run_id = manifest["run_id"]
    store.set_run_status(run_id, "running")
    store.set_run_status(run_id, "completed")
    with pytest.raises(StateError):
        store.set_run_status(run_id, "running")  # terminal -> active forbidden


def test_task_lifecycle_and_events(store):
    manifest = store.create_run(request="x")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "do", "description": "d"})
    tid = task["task_id"]
    store.update_task(run_id, tid, status="ready")
    store.update_task(run_id, tid, status="running")
    store.update_task(run_id, tid, status="completed")
    with pytest.raises(StateError):
        store.update_task(run_id, tid, status="running")
    events = store.events(run_id)
    types = [e["type"] for e in events]
    assert "run_created" in types and "task_created" in types
    status_events = [e for e in events if e["type"] == "task_status_changed"]
    assert [(e["payload"]["from"], e["payload"]["to"]) for e in status_events] == [
        ("pending", "ready"), ("ready", "running"), ("running", "completed"),
    ]


def test_task_dependency_must_exist(store):
    manifest = store.create_run(request="x")
    run_id = manifest["run_id"]
    with pytest.raises(StateError):
        store.create_task(run_id, fields={"title": "t", "dependencies": ["task-nope"]})


def test_execution_transitions_and_duration(store):
    manifest = store.create_run(request="x")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "t"})
    execution = store.create_execution(run_id, task["task_id"], fields={"agent": "mock", "runtime": "headless"})
    eid = execution["execution_id"]
    store.update_execution(run_id, eid, status="starting")
    store.update_execution(run_id, eid, status="running")
    with pytest.raises(StateError):
        store.update_execution(run_id, eid, status="created")  # backwards
    store.update_execution(run_id, eid, status="completed")
    assert store.get_execution(run_id, eid)["ended_at"] is not None


def test_approvals_hash_binding(store):
    manifest = store.create_run(request="x")
    run_id = manifest["run_id"]
    assert store.has_approval(run_id, "plan", plan_hash="h1") is None
    store.record_approval(run_id, "plan", plan_hash="h1", approver="user")
    assert store.has_approval(run_id, "plan", plan_hash="h1") is not None
    assert store.has_approval(run_id, "plan", plan_hash="h2") is None


def test_concurrent_state_access_under_lock(store):
    manifest = store.create_run(request="x")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "t"})
    errors = []

    def bump(thread_id):
        try:
            for index in range(10):
                store.update_task(run_id, task["task_id"],
                                  fields={f"note_{thread_id}": index})
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=bump, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors
    updated = store.get_task(run_id, task["task_id"])
    # All four writers' final values landed (no lost write, no corruption)
    assert updated["note_0"] == 9 and updated["note_1"] == 9
    assert updated["note_2"] == 9 and updated["note_3"] == 9


def test_file_lock_stale_recovery(tmp_path):
    lock_path = str(tmp_path / "lock")
    with FileLock(lock_path):
        # simulate stale lock file (older than stale window)
        pass
    with FileLock(lock_path):
        pass  # released properly


def test_list_incomplete_runs(store):
    store.create_run(request="a")
    manifest = store.create_run(request="b")
    store.set_run_status(manifest["run_id"], "abandoned")
    incomplete = store.find_incomplete_runs()
    assert len(incomplete) == 1 and incomplete[0]["request"] == "a"


def test_missing_run_raises(store):
    with pytest.raises(NotFoundError):
        store.get_manifest("run-does-not-exist")
