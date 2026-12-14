"""Mock agent adapter and CLI.

The mock agent exists so the entire orchestration path — headless runtime,
state, results, verification, worktrees, recovery — can be exercised end to
end without any real provider. It is a *test double*, clearly labeled; it is
never selected by default discovery unless the user authorizes ``mock``.

Mock protocol (scripts/mock_agent.py):
  mock-agent --version                       -> "mock-agent 1.0.0"
  mock-agent run [--model M] [--effort E] [--output-format json] -- "<prompt>"

Directives inside the prompt control behavior (deterministic, test-only):
  @mock: write <relative-path> = <content>   create a file in cwd
  @mock: fail                                exit 3 after emitting failure JSON
  @mock: crash                               exit 101 with traceback on stderr
  @mock: hang <seconds>                      sleep before completing (timeout tests)
  @mock: unauthenticated                     exit 42 (auth failure simulation)
"""

import json
import os
import sys

from .base import BaseAdapter


class MockAdapter(BaseAdapter):
    id = "mock"
    display_name = "Mock Agent (test double)"
    adapter_version = "1.0"
    executable_names = ["mock-agent"]
    headless = True
    structured_output = True
    cancellation = "supported"
    model_selection = "supported"
    effort_supported = True
    effort_map = {"minimal": "minimal", "low": "low", "medium": "medium", "high": "high", "extra_high": "xhigh"}
    auth_check = "unavailable"
    prompt_mode = "argv"
    limitations = [
        "test double only; must be explicitly authorized in agents.allow",
        "behavior is driven by @mock: directives in the prompt",
    ]

    def __init__(self):
        self._probe_cache = None

    def mock_script(self):
        return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "mock_agent.py")

    def resolve_executable(self):
        script = self.mock_script()
        return sys.executable if os.path.isfile(script) else None

    def probe(self, force=False):
        if self._probe_cache is not None and not force:
            return self._probe_cache
        script = self.mock_script()
        self._probe_cache = {
            "agent": self.id,
            "installed": os.path.isfile(script),
            "executable": script if os.path.isfile(script) else None,
            "version": "mock-agent 1.0.0" if os.path.isfile(script) else None,
            "version_source": "bundled",
            "probe_error": None,
            "probed_at": None,
        }
        return self._probe_cache

    def auth_status(self):
        return {"status": "not_applicable", "method": "mock"}

    def build_command(self, prompt, model=None, effort=None, extra_args=None):
        script = self.mock_script()
        argv = [
            sys.executable,
            script,
            "run",
            "--output-format", "json",
        ]
        if model:
            argv += ["--model", str(model)]
        if effort:
            cli_value = self.effort_cli_value(effort)
            argv += ["--effort", str(cli_value)]
        if extra_args:
            argv += list(extra_args)
        argv += ["--", prompt]
        return argv, "argv"

    def parse_output(self, stdout, stderr, exit_code):
        text = (stdout or "").strip()
        # The mock emits a single JSON object on stdout.
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return {
                    "status": data.get("status", "completed" if exit_code == 0 else "failed"),
                    "summary": data.get("summary", ""),
                    "structured": True,
                    "raw_ref": None,
                    "findings": data.get("findings", []),
                    "artifacts_declared": data.get("artifacts", []),
                    "model_observed": data.get("model"),
                    "effort_observed": data.get("effort"),
                }
        except (json.JSONDecodeError, ValueError):
            pass
        return super().parse_output(stdout, stderr, exit_code)

    def classify_error(self, exit_code, stderr, stdout=None):
        if exit_code == 42:
            return "authentication_failure"
        if exit_code == 101:
            return "process_crash"
        if exit_code == 3:
            return "task_failed"
        return super().classify_error(exit_code, stderr, stdout=stdout)


AdapterClass = MockAdapter
