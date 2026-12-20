"""Mock adapter — deterministic test agent.

The mock adapter drives `mock_agent.py`, a local script that behaves like a
headless coding agent: it accepts a prompt file, optional model/effort flags,
writes JSON output, honors a fail/exit-code contract, and can be told to hang
(timeout tests) or crash (failure tests).

It exists ONLY for tests and offline demonstrations. It is never eligible
through Default Discovery and must not be reported as a real agent
integration. See docs/testing.md.
"""

import json
import os

from .base import BaseAdapter, register

MOCK_AGENT_SCRIPT = os.path.join(os.path.dirname(__file__), "mock_agent.py")


class MockAdapter(BaseAdapter):
    id = "mock"
    display_name = "Mock Agent (test fixture)"
    adapter_version = "1.0"
    executable_names = ["python3"]
    documented_cli = "mock_agent.py v1 (in-repo test fixture)"

    def capabilities(self):
        return {
            "headless": True,
            "structured_output": True,
            "model_selection": True,
            "effort_selection": True,
            "cancellation": "supported",
            "authentication_check": "unsupported",
            "permission_flags": "unsupported",
            "session_continuation": "unsupported",
            "stdin_prompt": True,
        }

    def effort_mapping(self):
        return {e: e for e in ("minimal", "low", "medium", "high", "extra_high")}

    def known_models(self):
        return ["mock-fast", "mock-deep"]

    def auth_probe_argv(self):
        return None

    def find_executable(self):
        # Only "installed" when explicitly enabled for tests/demos.
        if os.environ.get("DELEGATE_ENABLE_MOCK") == "1" and os.path.isfile(MOCK_AGENT_SCRIPT):
            return MOCK_AGENT_SCRIPT
        return None

    def version_probe_argv(self):
        return ["python3", MOCK_AGENT_SCRIPT, "--version"]

    def build_command(self, execution, prompt_file, config):
        exe = self.find_executable()
        if exe is None:
            from ..errors import AuthorizationError
            raise AuthorizationError(
                "mock agent is not enabled; set DELEGATE_ENABLE_MOCK=1 (test use only)")
        argv = ["python3", MOCK_AGENT_SCRIPT, "--prompt-file", prompt_file]
        if execution.get("requested_model"):
            argv += ["--model", execution["requested_model"]]
        if execution.get("requested_effort"):
            argv += ["--effort", execution["requested_effort"]]
        return argv

    def parse_output(self, stdout, stderr, exit_code, execution):
        result = {
            "status": "unknown", "summary": None, "findings": [],
            "errors": [], "effective_model": None, "effective_effort": None,
        }
        try:
            payload = json.loads(stdout.strip().splitlines()[-1]) if stdout.strip() else {}
        except (ValueError, IndexError):
            payload = {}
        if isinstance(payload, dict):
            result["status"] = payload.get("status", result["status"])
            result["summary"] = payload.get("summary")
            result["findings"] = payload.get("findings", [])
            result["effective_model"] = payload.get("effective_model")
            result["effective_effort"] = payload.get("effective_effort")
        if exit_code is not None and exit_code != 0:
            result["status"] = "failed"
            result["errors"].append(stderr.strip() or "mock agent exited %s" % exit_code)
        return result


register(MockAdapter)
