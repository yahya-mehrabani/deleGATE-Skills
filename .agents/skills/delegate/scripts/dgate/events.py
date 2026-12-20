"""Event log contract (split from state.py per the consolidation target
layout; see docs/consolidation-assessment.md section 4).

Events are append-only JSONL records under the run directory
(`events.jsonl`). Every state mutation of record emits an event; recovery
and reporting read the log rather than inferring history. Event payloads
carry redaction-safe data only (callers redact before appending).
"""

import json
import os

from . import ids as IDS
from .locking import append_jsonl, now_iso

SCHEMA_VERSION = "1.0"


def make_event(event_type, run_id, *, task_id=None, execution_id=None, payload=None):
    """Build one canonical event record (never writes by itself)."""
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": IDS.new_event_id(),
        "event_type": event_type,
        "timestamp": now_iso(),
        "run_id": run_id,
        "task_id": task_id,
        "execution_id": execution_id,
        "payload": payload or {},
    }


def append_event(run_dir, event):
    """Append a built event to the run's events.jsonl (append-only)."""
    events_path = os.path.join(run_dir, "events.jsonl")
    append_jsonl(events_path, event)
    return event


def read_events(run_dir, event_type=None):
    """Read the run's event log, optionally filtered by type.

    Malformed trailing lines (a crash mid-append) are skipped, never fatal:
    the log is read best-effort and the incident is visible to the caller via
    the returned diagnostics dict.
    """
    events_path = os.path.join(run_dir, "events.jsonl")
    if not os.path.isfile(events_path):
        return [], {"skipped_malformed": 0}
    events = []
    skipped = 0
    with open(events_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue
            if event_type is None or record.get("event_type") == event_type:
                events.append(record)
    return events, {"skipped_malformed": skipped}
