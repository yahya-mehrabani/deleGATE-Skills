"""Gemini CLI adapter.

Targets the documented Gemini CLI non-interactive interface:
  gemini -m <model> -p "<prompt>" [--output-format json] [--approval-mode ...]

Authentication is normally via GOOGLE_API_KEY / gemini auth; the execution
layer never passes credentials through the allowlisted environment, so tasks
requiring interactive auth will surface as authentication failures at runtime.
"""

import json

from .base import BaseAdapter, register


class GeminiAdapter(BaseAdapter):
    id = "gemini"
    display_name = "Gemini CLI"
    adapter_version = "1.0"
    executable_names = ["gemini"]
    documented_cli = "gemini -p (non-interactive prompt mode)"

    def capabilities(self):
        return {
            "headless": True,
            "structured_output": True,
            "model_selection": True,
            "effort_selection": False,
            "cancellation": "unknown",
            "authentication_check": "unknown",
            "permission_flags": True,
            "session_continuation": False,
            "stdin_prompt": True,
        }

    def effort_mapping(self):
        return {}

    def known_models(self):
        return []

    def limitations(self):
        return [
            "No documented reasoning-effort flag on the non-interactive path.",
            "Requires credentials to be present in the host environment; "
            "delegate's allowlist never copies secret variables into agent "
            "processes, so interactive login flows are unsupported.",
        ]

    def build_command(self, execution, prompt_file, config):
        argv = ["gemini", "--output-format", "json"]
        if execution.get("requested_model"):
            argv += ["-m", execution["requested_model"]]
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
                    result["summary"] = payload.get("response") or payload.get("summary")
                    result["status"] = "completed" if payload.get("response") else "unknown"
                    stats = payload.get("stats") or {}
                    model_info = stats.get("models") or {}
                    if model_info:
                        result["effective_model"] = next(iter(model_info), None)
            except ValueError:
                result["summary"] = text[-2000:]
                result["status"] = "completed"
        if exit_code is not None and exit_code != 0:
            result["status"] = "failed"
            result["errors"].append(stderr.strip() or "gemini exited with code %s" % exit_code)
        return result


register(GeminiAdapter)
