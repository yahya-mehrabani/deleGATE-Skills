"""Results, artifacts, verification, redaction, path safety."""

import os

import pytest

from delegatelib import artifacts as artifacts_lib
from delegatelib import results as results_lib
from delegatelib import verification as verification_lib
from delegatelib.errors import ResultValidationError, UsageError
from delegatelib.paths import PathError


def make_result(**overrides):
    base = results_lib.build_result(
        run_id="run-1", task_id="task-1", execution_id="exec-1",
        agent="mock", runtime="headless", role="implementer", profile="implementation",
        status="completed", summary="did it",
    )
    base.update(overrides)
    return base


def test_result_validation_happy():
    assert results_lib.validate_result(make_result()) == []


def test_result_validation_missing_fields():
    errors = results_lib.validate_result({"schema_version": "1.0"})
    assert any("agent" in e for e in errors)
    assert any("status" in e for e in errors)


def test_result_validation_bad_schema_version():
    errors = results_lib.validate_result(make_result(schema_version="9.9"))
    assert any("schema_version" in e for e in errors)


def test_result_validation_bad_artifact_path():
    errors = results_lib.validate_result(
        make_result(artifacts=[{"type": "log", "path": "../../etc/passwd"}]))
    assert any("traverse" in e for e in errors)
    errors = results_lib.validate_result(
        make_result(artifacts=[{"type": "log", "path": "/etc/passwd"}]))
    assert any("traverse" in e for e in errors)


def test_result_validation_unknown_artifact_type():
    errors = results_lib.validate_result(
        make_result(artifacts=[{"type": "sqlite", "path": "a/b"}]))
    assert any("artifact type" in e for e in errors)


def test_invalid_result_never_accepted(store, cfg):
    manifest = store.create_run(request="r")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "t"})
    execution = store.create_execution(run_id, task["task_id"],
                                       fields={"agent": "mock", "runtime": "headless"})
    parsed = {"status": "completed", "summary": "x"}
    # Force an invalid record by corrupting agent identity after build
    bad_execution = dict(execution)
    bad_execution["agent"] = None
    updated, errors = results_lib.record_result(store, bad_execution, parsed, cfg)
    assert errors, "invalid result must produce validation errors"
    assert updated["result_validation"]["valid"] is False


def test_artifact_collection_with_hash_and_redaction(store, cfg, repo):
    manifest = store.create_run(request="a")
    run_id = manifest["run_id"]
    meta = artifacts_lib.collect_artifact(
        store, cfg, run_id, None, None,
        artifact_type="log", content="token: sk-abcdefghijklmnopqrs012345",
        name="secret.log",
    )
    run_dir = store.run_dir(run_id)
    path = os.path.join(run_dir, meta["path"])
    content = open(path).read()
    assert "sk-abcdefghijklmnopqrs012345" not in content
    assert "[REDACTED:openai-key]" in content
    assert meta["sha256"] and meta["size"] > 0
    assert meta["trust"] == "untrusted"
    listed = artifacts_lib.list_artifacts(run_dir)
    assert any(a["artifact_id"] == meta["artifact_id"] for a in listed)


def test_artifact_path_traversal_blocked(store, cfg):
    manifest = store.create_run(request="a")
    run_id = manifest["run_id"]
    with pytest.raises((PathError, UsageError)):
        artifacts_lib.collect_artifact(
            store, cfg, run_id, None, None,
            artifact_type="log", content="x", name="../../escape.log",
        )


def test_artifact_type_validated(store, cfg):
    manifest = store.create_run(request="a")
    run_id = manifest["run_id"]
    with pytest.raises(UsageError):
        artifacts_lib.collect_artifact(store, cfg, run_id, None, None,
                                       artifact_type="database", content="x")


def test_verification_pass_and_fail(store, cfg):
    manifest = store.create_run(request="v")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={
        "title": "t",
        "verification": {"commands": [{"name": "always-ok", "command": "true"}],
                         "required": True},
    })
    outcome = verification_lib.run_verification(store, cfg, run_id, task["task_id"])
    assert outcome["status"] == "passed"
    task = store.get_task(run_id, task["task_id"])
    assert task["verification_status"] == "passed"
    evidence = task["verification_results"][0]["evidence"]
    assert evidence["origin"] == "orchestrator"

    task2 = store.create_task(run_id, fields={
        "title": "t2",
        "verification": {"commands": [{"name": "always-fail", "command": "exit 1"}],
                         "required": True},
    })
    outcome2 = verification_lib.run_verification(store, cfg, run_id, task2["task_id"])
    assert outcome2["status"] == "failed"


def test_verification_requires_commands(store, cfg):
    manifest = store.create_run(request="v2")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "no verify"})
    with pytest.raises(UsageError):
        verification_lib.run_verification(store, cfg, run_id, task["task_id"])


def test_verification_runs_in_worktree_when_present(store, cfg):
    manifest = store.create_run(request="v3")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={
        "title": "t", "verification": {"commands": [{"name": "ls", "command": "ls marker.txt"}],
                                        "required": True},
    })
    from delegatelib import worktree as worktree_lib

    record = worktree_lib.create_worktree(store, cfg, run_id, task["task_id"], None, store.repo_root)
    open(os.path.join(record["path"], "marker.txt"), "w").write("x\n")
    execution = store.create_execution(run_id, task["task_id"],
                                       fields={"agent": "mock", "runtime": "headless"})
    store.update_execution(run_id, execution["execution_id"], fields={"worktree": record})
    outcome = verification_lib.run_verification(store, cfg, run_id, task["task_id"])
    assert outcome["status"] == "passed"
