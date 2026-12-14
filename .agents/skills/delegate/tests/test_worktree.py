"""Worktree lifecycle: create, diff, integrate, conflicts, cleanup safety."""

import os
import subprocess

import pytest

from delegatelib import worktree as worktree_lib
from delegatelib.errors import ExecutionError, StateError


def git(cwd, *args, check=True):
    completed = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check:
        assert completed.returncode == 0, completed.stderr
    return completed


def test_create_and_diff(repo, store, cfg):
    manifest = store.create_run(request="wt")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "mod"})
    record = worktree_lib.create_worktree(store, cfg, run_id, task["task_id"], None, repo)
    assert os.path.isdir(record["path"])
    assert record["branch"].startswith("delegate/")
    # The worktree must be isolated from the main repo
    (record["path"] / "x.txt") if False else None
    open(os.path.join(record["path"], "new.txt"), "w").write("content\n")
    git(record["path"], "add", "-A")
    git(record["path"], "commit", "-qm", "agent change")
    artifact, diff, status = worktree_lib.collect_diff(store, cfg, run_id, task["task_id"], None, record)
    assert "new.txt" in diff
    # Main repo unaffected
    assert not os.path.exists(os.path.join(repo, "new.txt"))
    assert record["diff_collected"] is True


def test_worktree_uncommitted_changes_diffed(repo, store, cfg):
    manifest = store.create_run(request="wt2")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "mod2"})
    record = worktree_lib.create_worktree(store, cfg, run_id, task["task_id"], None, repo)
    open(os.path.join(record["path"], "uncommitted.txt"), "w").write("data\n")
    artifact, diff, status = worktree_lib.collect_diff(store, cfg, run_id, task["task_id"], None, record)
    assert "uncommitted.txt" in diff  # intent-to-add makes untracked visible


def test_merge_integration(repo, store, cfg):
    manifest = store.create_run(request="int")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "merge-me"})
    record = worktree_lib.create_worktree(store, cfg, run_id, task["task_id"], None, repo)
    open(os.path.join(record["path"], "feature.txt"), "w").write("feature\n")
    git(record["path"], "add", "-A")
    git(record["path"], "commit", "-qm", "feature")
    worktree_lib.collect_diff(store, cfg, run_id, task["task_id"], None, record)
    outcome = worktree_lib.integrate(store, cfg, run_id, task["task_id"],
                                     strategy="merge", worktree_record=record)
    assert outcome["status"] == "integrated"
    assert os.path.exists(os.path.join(repo, "feature.txt"))


def test_merge_conflict_preserves_user_state(repo, store, cfg):
    manifest = store.create_run(request="conflict")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "conflicting"})
    record = worktree_lib.create_worktree(store, cfg, run_id, task["task_id"], None, repo)
    open(os.path.join(record["path"], "README.md"), "w").write("agent version\n")
    git(record["path"], "add", "-A")
    git(record["path"], "commit", "-qm", "agent rewrote readme")
    worktree_lib.collect_diff(store, cfg, run_id, task["task_id"], None, record)
    # User diverges on the same file
    open(os.path.join(repo, "README.md"), "w").write("user version\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "user rewrote readme")
    with pytest.raises(ExecutionError):
        worktree_lib.integrate(store, cfg, run_id, task["task_id"],
                               strategy="merge", worktree_record=record)
    readme = open(os.path.join(repo, "README.md")).read()
    assert "agent version" not in readme  # abort preserved the user's content
    status = git(repo, "status", "--porcelain").stdout.strip()
    assert status == ""  # no merge in progress left behind


def test_integration_refuses_dirty_user_tree(repo, store, cfg):
    manifest = store.create_run(request="dirty")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "t"})
    record = worktree_lib.create_worktree(store, cfg, run_id, task["task_id"], None, repo)
    open(os.path.join(record["path"], "f.txt"), "w").write("x\n")
    git(record["path"], "add", "-A")
    git(record["path"], "commit", "-qm", "change")
    worktree_lib.collect_diff(store, cfg, run_id, task["task_id"], None, record)
    # TRACKED uncommitted user change (untracked files are protected by git
    # itself; tracked modifications are what integration must refuse to mix with)
    open(os.path.join(repo, "README.md"), "w").write("user work in progress\n")
    with pytest.raises(StateError):
        worktree_lib.integrate(store, cfg, run_id, task["task_id"],
                               strategy="merge", worktree_record=record)
    readme = open(os.path.join(repo, "README.md")).read()
    assert readme == "user work in progress\n"  # untouched


def test_cleanup_keeps_unmerged_branch_unless_forced(repo, store, cfg):
    manifest = store.create_run(request="clean")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "c"})
    record = worktree_lib.create_worktree(store, cfg, run_id, task["task_id"], None, repo)
    open(os.path.join(record["path"], "zz.txt"), "w").write("z\n")
    git(record["path"], "add", "-A")
    git(record["path"], "commit", "-qm", "unmerged")
    worktree_lib.collect_diff(store, cfg, run_id, task["task_id"], None, record)
    outcome = worktree_lib.cleanup_worktree(store, run_id, task["task_id"], record)
    assert outcome["removed"] is True
    assert outcome["branch_outcome"] == "kept_unmerged"
    branches = git(repo, "branch", "--list").stdout
    assert record["branch"] in branches


def test_baseline_user_changes_protected(repo, store, cfg):
    open(os.path.join(repo, "wip.txt"), "w").write("user changes\n")
    manifest = store.create_run(request="base")
    run_id = manifest["run_id"]
    task = store.create_task(run_id, fields={"title": "b"})
    record = worktree_lib.create_worktree(store, cfg, run_id, task["task_id"], None, repo)
    assert record["baseline_dirty"] is True
    assert os.path.exists(os.path.join(repo, "wip.txt"))
    assert not os.path.exists(os.path.join(record["path"], "wip.txt"))  # not included
