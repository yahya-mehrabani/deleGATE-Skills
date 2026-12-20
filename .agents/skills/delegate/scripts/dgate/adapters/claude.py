"""Claude Code adapter.

Targets the documented Claude Code non-interactive interface:
  claude -p "<prompt>" --output-format json [--model <model>] [--permission-mode <mode>]

Effort selection: Claude Code does not document a reasoning-effort flag, so
canonical effort levels are unsupported here (not silently mapped).

Version/auth probing depends on the installed CLI; values that cannot be
verified remain `unknown`. Command construction below has NOT been verified
against an installed CLI in this repository's development environment — see
docs/agent-adapters.md and docs/host-compatibility.md.
"""

import json

from .base import BaseAdapter, register


class ClaudeAdapter(BaseAdapter):
    id = "claude"
    display_name = "Claude Code"
    adapter_version = "1.0"
    executable_names = ["claude"]
    documented_cli = "claude -p (non-interactive print mode), output-format json"

    def capabilities(self):
        return {
            "headless": True,
            "structured_output": True,
            "model_selection": True,
            "effort_selection": False,
            "cancellation": "unknown",
            "authentication_check": "unknown",
            "permission_flags": True,
            "session_continuation": True,
            "stdin_prompt": True,
        }

    def limitations(self):
        return [
            "No documented reasoning-effort flag; canonical efforts are unsupported.",
            "Structured output shape may vary between CLI versions; parsing is best-effort.",
            "Command flags below are unverified in this build environment; validate "
            "against `claude --help` on the target host before production use.",
        ]

    def effort_mapping(self):
        return {}

    def known_models(self):
        return []

    def build_command(self, execution, prompt_file, config):
        argv = ["claude", "--print", "--output-format", "json"]
        if execution.get("requested_model"):
            argv += ["--model", execution["requested_model"]]
        argv.append(prompt_file)
        return argv

    def parse_output(self, stdout, stderr, exit_code, execution):
        result = {
            "status": "unknown", "summary": None, "findings": [],
            "errors": [], "effective_model": execution.get("requested_model"),
            "effective_effort": None,
        }
        text = stdout.strip()
        if text:
            try:
                payload = json.loads(text.splitlines()[-1])
                if isinstance(payload, dict):
                    subtype = payload.get("subtype")
                    result["status"] = "completed" if payload.get("type") == "result" and subtype == "success" else (
                        "failed" if payload.get("is_error") else result["status"])
                    result["summary"] = payload.get("result") or payload.get("summary")
                    result["effective_model"] = payload.get("model")
            except ValueError:
                result["summary"] = text[-2000:]
        if exit_code is not None and exit_code != 0:
            result["status"] = "failed"
            result["errors"].append(stderr.strip() or "claude exited with code %s" % exit_code)
        return result


register(ClaudeAdapter)
