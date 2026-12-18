"""Adapter contract tests: discovery, command construction, output parsing,
error classification, and unsupported capabilities."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import helpers  # noqa: E402,F401  (adds dgate to sys.path)

from dgate.adapters import base as A  # noqa: E402
from dgate.errors import ValidationError  # noqa: E402


class TestRegistry(unittest.TestCase):
    def test_all_builtin_adapters_registered(self):
        registry = A.build_registry()
        for agent_id in ("claude", "codex", "opencode", "gemini", "antigravity", "mock"):
            self.assertIn(agent_id, registry)

    def test_unknown_agent_rejected(self):
        with self.assertRaises(ValidationError):
            A.get_adapter("skynet")

    def test_mock_requires_explicit_enable(self):
        saved = os.environ.pop("DELEGATE_ENABLE_MOCK", None)
        try:
            adapter = A.get_adapter("mock")
            self.assertIsNone(adapter.find_executable())
        finally:
            if saved is not None:
                os.environ["DELEGATE_ENABLE_MOCK"] = saved

    def test_capability_unknowns_preserved(self):
        descriptor = A.get_adapter("antigravity").discover()
        self.assertEqual(descriptor["capabilities"]["headless"], "unknown")
        self.assertIn("Discovery-only", " ".join(descriptor["limitations"]) or "")

    def test_antigravity_refuses_to_execute(self):
        adapter = A.get_adapter("antigravity")
        with self.assertRaises(ValidationError):
            adapter.build_command({}, "/tmp/prompt.md", {})


class TestCodexAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = A.get_adapter("codex")

    def test_command_construction(self):
        execution = {"requested_model": "gpt-6", "requested_effort": "extra_high"}
        argv = self.adapter.build_command(execution, "/tmp/prompt.md", {})
        self.assertEqual(argv[0], "codex")
        self.assertIn("exec", argv)
        self.assertIn("-m", argv)
        self.assertIn("gpt-6", argv)
        joined = " ".join(argv)
        self.assertIn('model_reasoning_effort="xhigh"', joined)
        self.assertEqual(argv[-1], "-")

    def test_effort_mapping_is_explicit(self):
        mapping = self.adapter.effort_mapping()
        self.assertEqual(mapping["extra_high"], "xhigh")
        self.assertNotIn("bogus", mapping)

    def test_unsupported_effort_rejected(self):
        execution = {"requested_effort": "bogus"}
        with self.assertRaises(ValidationError):
            self.adapter.build_command(execution, "/tmp/prompt.md", {})

    def test_output_parsing_json_events(self):
        stdout = '\n{"msg":{"type":"task_complete"}}\n{"msg":{"type":"agent_message","message":"done things"}}\n'
        result = self.adapter.parse_output(stdout, "", 0, {})
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["summary"], "done things")

    def test_error_classification(self):
        self.assertEqual(self.adapter.classify_error(1, "fatal: auth failed"),
                         "authentication_failure")
        self.assertEqual(self.adapter.classify_error(1, "permission denied"),
                         "permission_denied")
        self.assertEqual(self.adapter.classify_error(137, ""), "process_crash")


class TestClaudeAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = A.get_adapter("claude")

    def test_command_construction(self):
        argv = self.adapter.build_command({"requested_model": "claude-opus"},
                                          "/tmp/prompt.md", {})
        self.assertEqual(argv[0], "claude")
        self.assertIn("--print", argv)
        self.assertIn("claude-opus", argv)

    def test_effort_unsupported_not_silently_mapped(self):
        warnings, errors = self.adapter.validate_request(
            {"requested_effort": "high"}, {})
        self.assertTrue(any("effort" in e for e in errors))

    def test_output_parsing(self):
        stdout = '{"type":"result","subtype":"success","result":"all done","model":"claude-opus"}'
        result = self.adapter.parse_output(stdout, "", 0, {})
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["summary"], "all done")
        self.assertEqual(result["effective_model"], "claude-opus")


class TestMockAdapter(unittest.TestCase):
    def test_capabilities(self):
        adapter = A.get_adapter("mock")
        caps = adapter.capabilities()
        self.assertTrue(caps["headless"])
        self.assertEqual(caps["structured_output"], True)

    def test_command_construction(self):
        adapter = A.get_adapter("mock")
        execution = {"requested_model": "mock-deep", "requested_effort": "high"}
        argv = adapter.build_command(execution, "/tmp/prompt.md", {})
        self.assertIn("--model", argv)
        self.assertIn("mock-deep", argv)
        self.assertIn("--effort", argv)

    def test_validate_request_model_warning(self):
        adapter = A.get_adapter("mock")
        warnings, errors = adapter.validate_request({"requested_model": "unknown-m"}, {})
        self.assertTrue(any("documented model list" in w for w in warnings))
        self.assertEqual(errors, [])


class TestMultipleInstancesContract(unittest.TestCase):
    def test_same_agent_distinct_executions(self):
        from dgate import state as S
n        ex1 = S.make_execution("run-x", "T1", "codex", "headless")
        ex2 = S.make_execution("run-x", "T1", "codex", "headless")
        self.assertNotEqual(ex1["execution_id"], ex2["execution_id"])
        self.assertEqual(ex1["agent_id"], ex2["agent_id"])


if __name__ == "__main__":
    unittest.main()
