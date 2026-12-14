"""Agent adapters: discovery, capabilities, command construction, parsing, errors."""

import json

import pytest

from delegatelib.adapters import all_adapter_ids, get_adapter, adapter_registry
from delegatelib.errors import SecurityError


def test_registry_contains_expected_agents():
    ids = all_adapter_ids()
    for expected in ("claude", "codex", "opencode", "gemini", "agy", "mock"):
        assert expected in ids


def test_capability_descriptors_are_versioned_and_honest():
    for agent_id, capability in adapter_registry().items():
        assert capability["adapter_version"]
        assert isinstance(capability["limitations"], list)
        assert "installed" in capability
        # No capability claims beyond known/unknown/boolean
        headless = capability["execution"]["headless"]
        assert headless in (True, False, "unknown")


def test_mock_command_construction():
    adapter = get_adapter("mock")
    argv, mode = adapter.build_command("hello world", model="m1", effort="high")
    assert mode == "argv"
    assert "--model" in argv and "m1" in argv
    assert "--effort" in argv and "high" in argv
    assert argv[-1] == "hello world"


def test_mock_effort_mapping():
    adapter = get_adapter("mock")
    assert adapter.effort_cli_value("extra_high") == "xhigh"
    with pytest.raises(ValueError):
        adapter.effort_cli_value("bogus")


def test_claude_effort_request_is_refused_not_dropped():
    adapter = get_adapter("claude")
    with pytest.raises(ValueError):
        adapter.build_command("p", model="m", effort="high")


def test_codex_effort_maps_to_config_override():
    adapter = get_adapter("codex")
    argv, _ = adapter.build_command("p", model="gpt-x", effort="extra_high")
    joined = " ".join(argv)
    assert "model_reasoning_effort=xhigh" in joined
    assert "-m" in argv and "gpt-x" in argv


def test_agy_refuses_execution_with_explicit_limitation():
    adapter = get_adapter("agy")
    with pytest.raises(NotImplementedError):
        adapter.build_command("p")


def test_mock_parse_output_structured():
    adapter = get_adapter("mock")
    payload = json.dumps({"status": "completed", "summary": "did the thing",
                          "findings": ["f1"], "model": "m1", "effort": "high"})
    parsed = adapter.parse_output(payload, "", 0)
    assert parsed["status"] == "completed"
    assert parsed["structured"] is True
    assert parsed["model_observed"] == "m1"


def test_mock_parse_failure_status():
    adapter = get_adapter("mock")
    parsed = adapter.parse_output(json.dumps({"status": "failed", "summary": "no"}), "", 3)
    assert parsed["status"] == "failed"


def test_fallback_parse_uses_exit_code():
    adapter = get_adapter("mock")
    parsed = adapter.parse_output("plain text output", "err", 0)
    assert parsed["status"] == "completed" and parsed["structured"] is False


def test_error_classification():
    adapter = get_adapter("mock")
    assert adapter.classify_error(127, "") == "startup_failure"
    assert adapter.classify_error(126, "") == "permission_denied"
    assert adapter.classify_error(1, "fatal: authentication failed") == "authentication_failure"
    assert adapter.classify_error(42, "") == "authentication_failure"
    assert adapter.classify_error(101, "boom") == "process_crash"


def test_claude_json_parse():
    adapter = get_adapter("claude")
    stdout = json.dumps({"type": "result", "subtype": "success", "is_error": False,
                         "result": "all done", "session_id": "s1", "model": "claude-x"})
    parsed = adapter.parse_output(stdout, "", 0)
    assert parsed["status"] == "completed" and parsed["structured"] is True
    assert parsed["summary"] == "all done"
    assert parsed["model_observed"] == "claude-x"


def test_codex_jsonl_parse():
    adapter = get_adapter("codex")
    events = [
        json.dumps({"type": "item.completed", "item": {"item_type": "agent_message", "text": "final answer"}}),
    ]
    parsed = adapter.parse_output("\n".join(events), "", 0)
    assert parsed["status"] == "completed"
    assert parsed["summary"] == "final answer"


def test_herdr_command_guard_rejects_bare_and_server_stop():
    from delegatelib.runtimes.herdr import HerdrRuntime

    runtime = HerdrRuntime()
    with pytest.raises(SecurityError):
        runtime.validate_command(["herdr"])
    with pytest.raises(SecurityError):
        runtime.validate_command(["herdr", "server", "stop"])
    runtime.validate_command(["herdr", "--help"])  # fine
