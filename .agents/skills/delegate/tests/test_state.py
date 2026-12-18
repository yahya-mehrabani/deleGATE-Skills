"""State store tests: atomic writes, locking, transitions, events, recovery."""

import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from helpers import DelegateTestCase  # noqa: E402

from dgate import state as S  # noqa: E402
from dgate.errors import ConflictError, ValidationError  # noqa: E402


class TestIds(unittest.TestCase):
    def test_ids_safe_and_unique(self):
        from dgate import ids as IDS
        runs = {IDS.new_run_id() for _ in range(50)}
        self.assertEqual(len(runs), 50)
        for rid in runs:
            self.assertTrue(IDS.is_safe_id(rid))
        self.assertFalse(IDS.is_safe_id("../evil"))
        self.assertFalse(IDS.is_safe_id("task-../../x"))
        self.assertFalse(IDS.is_safe_id(""))

    def test_execution_ids_unique(self):
        from dgate import ids as IDS
        self.assertEqual(len({IDS.new_execution_id() for _ in range(100)}), 100)


class TestAtomicWrites(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp(prefix="dgstate-")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_atomic_write_leaves_no_tmp(self):
        path = os.path.join(self.dir, "sub", "file.json")
        S.atomic_write_json(path, {"a": 1})
        with open(path) as fh:
            self.assertEqual(json.load(fh), {"a": 1})
        self.assertEqual([f for f in os.listdir(os.path.dirname(path)) if ".tmp." in f], [])

    def test_append_jsonl(self):
        path = os.path.join(self.dir, "events.jsonl")
        S.append_jsonl(path, {"i": 1})
        S.append_jsonl(path, {"i": 2})
        with open(path) as fh:
            lines = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual([l["i"] for l in lines], [1, 2])


class TestStateMachines(DelegateTestCase):
    def make_run(self):
        cfg, store, orch = components = None, None, None
        from dgate import state as S
        store = S.StateStore(self.repo)
        run = S.make_run(request="r")
        store.create_run(run)
        return store, run

    def test_valid_task_transitions(self):
        store, run = self.make_run()
        task = S.make_task(run["run_id"], "do thing")
        store.add_task(run["run_id"], task)
        store.update_task(run["run_id"], task["task_id"],
                          lambda t: t.update({"status": "ready"}))
        store.update_task(run["run_id"], task["task_id"],
                          lambda t: t.update({"status": "running"}))
        store.update_task(run["run_id"], task["task_id"],
                          lambda t: t.update({"status": "completed"}))
        self.assertEqual(store.get_task(run["run_id"], task["task_id"])["status"],
                         "completed")

    def test_invalid_transition_rejected(self):
        store, run = self.make_run()
        task = S.make_task(run["run_id"], "do thing")
        store.add_task(run["run_id"], task)
        with self.assertRaises(ValidationError):
            store.update_task(run["run_id"], task["task_id"],
                              lambda t: t.update({"status": "completed"}))

    def test_terminal_task_not_silently_reactivated(self):
        store, run = self.make_run()
        task = S.make_task(run["run_id"], "do thing")
        store.add_task(run["run_id"], task)
        for status in ("ready", "running", "failed"):
            store.update_task(run["run_id"], task["task_id"],
                              lambda t: t.update({"status": status}))
        with self.assertRaises(ValidationError):
            store.update_task(run["run_id"], task["task_id"],
                              lambda t: t.update({"status": "ready"}))
        # Explicit restart (force) is permitted and recorded.
        store.update_task(run["run_id"], task["task_id"],
                          lambda t: t.update({"status": "ready"}), force=True)
        self.assertEqual(store.get_task(run["run_id"], task["task_id"])["status"], "ready")

    def test_invalid_execution_transition_rejected(self):
        store, run = self.make_run()
        task = S.make_task(run["run_id"], "t")
        store.add_task(run["run_id"], task)
        ex = S.make_execution(run["run_id"], task["task_id"], "mock", "headless")
        store.add_execution(run["run_id"], ex)
        with self.assertRaises(ValidationError):
            store.update_execution(run["run_id"], ex["execution_id"],
                                   lambda e: e.update({"status": "completed"}))

    def test_duplicate_execution_prevented(self):
        store, run = self.make_run()
        task = S.make_task(run["run_id"], "t")
        store.add_task(run["run_id"], task)
        ex = S.make_execution(run["run_id"], task["task_id"], "mock", "headless")
        store.add_execution(run["run_id"], ex)
        store.update_execution(run["run_id"], ex["execution_id"],
                               lambda e: e.update({"status": "running"}))
        store.update_task(run["run_id"], task["task_id"],
                          lambda t: t.update({"status": "ready"}))
        store.update_task(run["run_id"], task["task_id"],
                          lambda t: t.update({"status": "running"}))
        with self.assertRaises(ConflictError):
            store.add_execution(run["run_id"],
                                S.make_execution(run["run_id"], task["task_id"],
                                                 "mock", "headless"))

    def test_event_log_appends(self):
        store, run = self.make_run()
        store.record_event(run["run_id"], "test_event", payload={"x": 1})
        store.record_event(run["run_id"], "test_event", payload={"x": 2})
        events = store.read_events(run["run_id"])
        self.assertEqual(events[0]["event_type"], "run_created")
        self.assertEqual([e["payload"]["x"] for e in events if e["event_type"] == "test_event"],
                         [1, 2])
        for event in events:
            self.assertTrue(event["event_id"].startswith("evt-"))

    def test_unknown_dependency_rejected(self):
        store, run = self.make_run()
        task = S.make_task(run["run_id"], "t", dependencies=["nope"])
        with self.assertRaises(ValidationError):
            store.add_task(run["run_id"], task)

    def test_concurrent_state_updates_serialize(self):
        store, run = self.make_run()
        task = S.make_task(run["run_id"], "t")
        store.add_task(run["run_id"], task)
        errors = []

        def bump():
            try:
                for _ in range(10):
                    store.update_task(run["run_id"], task["task_id"],
                                      lambda t: t.update({"bumps": t.get("bumps", 0) + 1}))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=bump) for _ in range(4)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(errors, [])
        self.assertEqual(store.get_task(run["run_id"], task["task_id"])["bumps"], 40)

    def test_run_status_transitions_validated(self):
        store, run = self.make_run()
        store.update_manifest(run["run_id"], lambda m: m.update({"status": "planned"}))
        with self.assertRaises(ValidationError):
            store.update_manifest(run["run_id"], lambda m: m.update({"status": "completed"}))


if __name__ == "__main__":
    unittest.main()
