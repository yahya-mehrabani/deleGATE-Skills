"""Append-oriented event log per run.

Every meaningful lifecycle change becomes an event: run/task/execution
creation, status changes, approvals, artifacts, verification, failures,
cancellations, recovery. The log is the audit trail recovery is built on.
"""

import os
import time

from . import ids as ids_lib
from .atomicio import append_jsonl, read_jsonl


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def events_path(run_dir):
    return os.path.join(run_dir, "events.jsonl")


def append_event(run_dir, run_id, event_type, payload=None, task_id=None, execution_id=None):
    record = {
        "event_id": ids_lib.new_event_id(),
        "timestamp": now_iso(),
        "run_id": run_id,
        "task_id": task_id,
        "execution_id": execution_id,
        "type": event_type,
        "payload": payload or {},
    }
    append_jsonl(events_path(run_dir), record)
    return record


def read_events(run_dir, event_type=None, task_id=None, execution_id=None):
    events = read_jsonl(events_path(run_dir))
    if event_type:
        events = [e for e in events if e.get("type") == event_type]
    if task_id:
        events = [e for e in events if e.get("task_id") == task_id]
    if execution_id:
        events = [e for e in events if e.get("execution_id") == execution_id]
    return events


EVENT_TYPES = [
    "run_created",
    "run_status_changed",
    "plan_generated",
    "approval_requested",
    "approval_granted",
    "approval_denied",
    "task_created",
    "task_status_changed",
    "task_blocked",
    "task_unblocked",
    "execution_created",
    "execution_status_changed",
    "process_started",
    "input_submitted",
    "worktree_created",
    "worktree_diff_collected",
    "worktree_integrated",
    "worktree_cleaned",
    "artifact_collected",
    "result_recorded",
    "result_validated",
    "verification_completed",
    "adjudication_recorded",
    "execution_failed",
    "execution_timed_out",
    "cancellation_requested",
    "cancellation_outcome",
    "recovery_performed",
    "integration_completed",
    "integration_conflict",
    "cleanup_completed",
    "warning",
]
