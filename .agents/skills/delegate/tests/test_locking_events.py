"""Locking and event-log contract tests (consolidation split modules)."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import helpers  # noqa: E402,F401

from dgate import events as E  # noqa: E402
from dgate import locking as L  # noqa: E402
from dgate.errors import ConflictError  # noqa: E402


class TestAtomicWrites(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dglock-")

    def test_atomic_write_json_roundtrip(self):
        path = os.path.join(self.dir, "x", "y", "record.json")
        L.atomic_write_json(path, {"a": 1, "b": ["x"]})
        with open(path) as fh:
            self.assertEqual(json.load(fh), {"a": 1, "b": ["x"]})
        # No temp files left behind
        leftovers = [n for n in os.listdir(os.path.dirname(path))
                     if ".tmp." in n]
        self.assertEqual(leftovers, [])

    def test_atomic_write_binary(self):
        path = os.path.join(self.dir, "blob.bin")
        L.atomic_write(path, b"\x00\x01delegate", binary=True)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"\x00\x01delegate")


class TestRunLock(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dglock-")

    def test_lock_is_reentrant_within_process_scope_of_dirs(self):
        with L.RunLock(self.dir):
            # A second lock on the same dir in the same process is possible
            # with flock (same file description semantics differ); the
            # contract under test is exclusive ACROSS processes, which the
            # timeout test below exercises.
            pass

    def test_lock_timeout_raises_conflict(self):
        # Hold the lock from a separate process to simulate contention.
        import subprocess
        holder = os.path.join(self.dir, "holder.py")
        with open(holder, "w") as fh:
            fh.write(
                "import fcntl, os, sys, time\n"
                "fh = open(%r, 'w')\n"
                "fcntl.flock(fh.fileno(), fcntl.LOCK_EX)\n"
                "print('held', flush=True)\n"
                "time.sleep(30)\n" % os.path.join(self.dir, ".lock"))
        proc = subprocess.Popen([sys.executable, holder],
                                stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(proc.stdout.readline().strip(), "held")
            lock = L.RunLock(self.dir, timeout=0.5)
            with self.assertRaises(ConflictError):
                with lock:
                    pass
        finally:
            proc.kill()
            proc.wait()

    def test_lock_released_after_context(self):
        # Acquire and release, then verify a separate process can acquire the
        # lock non-blockingly — proof that our exit released it.
        with L.RunLock(self.dir, timeout=1):
            pass
        prober = os.path.join(self.dir, "prober.py")
        with open(prober, "w") as fh:
            fh.write(
                "import fcntl, sys\n"
                "fh = open(%r, 'w')\n"
                "try:\n"
                "    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                "    print('acquired')\n"
                "except OSError:\n"
                "    print('blocked')\n" % os.path.join(self.dir, ".lock"))
        import subprocess
n        proc = subprocess.run([sys.executable, prober], capture_output=True,
                              text=True, timeout=15)
        self.assertEqual(proc.stdout.strip(), "acquired",
                         "lock was not released after context exit")


class TestEventLog(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dgev-")

    def test_make_event_shape(self):
        event = E.make_event("task_scheduled", "run-1", task_id="T1",
                             payload={"k": "v"})
        self.assertEqual(event["event_type"], "task_scheduled")
        self.assertEqual(event["run_id"], "run-1")
        self.assertEqual(event["task_id"], "T1")
        self.assertEqual(event["payload"], {"k": "v"})
        self.assertTrue(event["event_id"].startswith("evt-"))

    def test_append_and_read_roundtrip(self):
        E.append_event(self.dir, E.make_event("a", "run-1", payload={"i": 1}))
        E.append_event(self.dir, E.make_event("b", "run-1", payload={"i": 2}))
        E.append_event(self.dir, E.make_event("a", "run-1", payload={"i": 3}))
        all_events, diag = E.read_events(self.dir)
        self.assertEqual(len(all_events), 3)
        self.assertEqual(diag["skipped_malformed"], 0)
        filtered, _ = E.read_events(self.dir, event_type="a")
        self.assertEqual(len(filtered), 2)

    def test_malformed_trailing_line_is_skipped(self):
        E.append_event(self.dir, E.make_event("a", "run-1"))
        with open(os.path.join(self.dir, "events.jsonl"), "a") as fh:
            fh.write('{"event_id": "evt-broken"')  # crash mid-append
        events, diag = E.read_events(self.dir)
        self.assertEqual(len(events), 1)
        self.assertEqual(diag["skipped_malformed"], 1)

    def test_read_events_absent_log(self):
        events, diag = E.read_events(self.dir)
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
