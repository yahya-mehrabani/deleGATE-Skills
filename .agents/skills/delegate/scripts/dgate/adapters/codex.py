"""OpenAI Codex CLI adapter.

Targets the documented Codex CLI non-interactive interface:
  codex exec [--json] [-m <model>] [-c model_reasoning_effort="<level>"]
             [--sandbox read-only|workspace-write] [--skip-git-repo-check] -

The prompt is submitted via stdin (the trailing `-` argument). Canonical
efforts map to Codex reasoning-effort values via `effort_mapping()`. As with
all adapters, actual support depends on the installed CLI version and must be
verified on the target host (see docs/agent-adapters.md).
"""

import json

from .base import BaseAdapter, register


class CodexAdapter(BaseAdapter):
    id = "codex"
    display_name = "OpenAI Codex CLI"
    adapter_version = "1.0"
    executable_names = ["codex"]
    documented_cli = "codex exec --json (non-interactive exec mode, JSON events)"

    def capabilities(self):
        return {
            "headless": True,
            "structured_output": True,
            "model_selection": True,
            "effort_selection": True,
            "cancellation": "unknown",
            "authentication_check": "unknown",
            "permission_flags": True,
            "session_continuation": True,
            "stdin_prompt": True,
        }

    def effort_mapping(self):
        # Codex documents minimal/low/medium/high/xhigh reasoning efforts.
        return {
            "minimal": "minimal",
            "low": "low",
            "medium": "medium",
            "high": "high",
            "extra_high": "xhigh",
        }

    def known_models(self):
        return []

    def limitations(self):
        return [
            "Effort mapping (extra_high -> xhigh) must be validated against the "
            "installed CLI; unsupported values cause explicit failures, never "
            "silent downgrades.",
            "Sandbox mode is kept conservative (workspace-write only when the "
            "task modifies the repository).",
        ]

    def build_command(self, execution, prompt_file, config):
        argv = ["codex", "exec", "--json", "--skip-git-repo-check"]
        if execution.get("requested_model"):
            argv += ["-m", execution["requested_model"]]
        if execution.get("requested_effort"):
            mapped = self.effort_mapping().get(execution["requested_effort"])
            if mapped is None:
                from ..errors import ValidationError
                raise ValidationError(
                    "effort %r unsupported by codex adapter" % execution["requested_effort"])
            argv += ["-c", 'model_reasoning_effort="%s"' % mapped]
        argv.append("-")
        return argv

    def prompt_stdin(self, prompt_file):
        with open(prompt_file, "r", encoding="utf-8") as fh:
            return fh.read()

    def parse_output(self, stdout, stderr, exit_code, execution):
        result = {
            "status": "unknown", "summary": None, "findings": [],
            "errors": [], "effective_model": None, "effective_effort": None,
        }
        agent_message = None
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            msg = event.get("msg") or {}
            etype = msg.get("type") or event.get("type")
            if etype == "agent_message":
                agent_message = msg.get("message")
            if etype == "task_complete":
                result["status"] = "completed"
            if etype == "error" or event.get("error"):
                result["errors"].append(str(msg.get("message") or event.get("error"))[:500])
        result["summary"] = agent_message
        if exit_code is not None and exit_code != 0:
            result["status"] = "failed"
            result["errors"].append(stderr.strip() or "codex exited with code %s" % exit_code)
        return result


register(CodexAdapter)
