"""OpenAI Codex adapter.

Command construction is based on Codex CLI's documented non-interactive
interface: ``codex exec [--json] "<prompt>"``. Model via ``-m/--model``.
Reasoning effort is applied through the documented config override
``-c model_reasoning_effort=<value>`` where the CLI supports it (values
minimal|low|medium|high|xhigh). Sandbox/permission flags that would weaken
isolation are never set automatically.

The exact config-override support depends on the installed version; when it
is unavailable the adapter surfaces the failure explicitly instead of
retrying with weakened flags.
"""

from .base import BaseAdapter


class CodexAdapter(BaseAdapter):
    id = "codex"
    display_name = "OpenAI Codex CLI"
    adapter_version = "1.0"
    executable_names = ["codex"]
    headless = True
    structured_output = True
    cancellation = "supported"
    model_selection = "supported"
    effort_supported = True
    effort_map = {
        "minimal": "minimal",
        "low": "low",
        "medium": "medium",
        "high": "high",
        "extra_high": "xhigh",
    }
    auth_check = "available"
    prompt_mode = "argv"
    limitations = [
        "--json event stream shape depends on CLI version; parse is defensive",
        "effort applied via -c model_reasoning_effort; older CLIs may reject the override",
        "approval/sandbox bypass flags are never used",
    ]

    def auth_status(self):
        import os

        auth_file = os.path.expanduser("~/.codex/auth.json")
        if os.path.isfile(auth_file):
            return {"status": "authenticated", "method": "~/.codex/auth.json present (heuristic)"}
        if self.resolve_executable() is None:
            return {"status": "unknown", "method": None}
        return {"status": "unknown", "method": None}

    def build_command(self, prompt, model=None, effort=None, extra_args=None):
        argv = ["codex", "exec", "--json"]
        if model:
            argv += ["-m", str(model)]
        if effort is not None:
            cli_value = self.effort_cli_value(effort)
            argv += ["-c", f"model_reasoning_effort={cli_value}"]
        if extra_args:
            argv += list(extra_args)
        argv.append(prompt)
        return argv, "argv"

    def parse_output(self, stdout, stderr, exit_code):
        import json

        text = (stdout or "").strip()
        messages = []
        last_agent_message = None
        if text:
            for line in text.splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    event = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                item = event.get("item") or {}
                if event.get("type") == "item.completed" and item.get("item_type") == "agent_message":
                    last_agent_message = item.get("text")
                if event.get("type") == "item.completed" and item.get("item_type") in (
                    "reasoning",
                    "command_execution",
                ):
                    continue
        if last_agent_message is not None:
            return {
                "status": "completed" if exit_code == 0 else "failed",
                "summary": self._tail(last_agent_message),
                "structured": True,
                "raw_ref": None,
            }
        if not text and exit_code != 0:
            return super().parse_output(stdout, stderr, exit_code)
        return super().parse_output(stdout, stderr, exit_code)


AdapterClass = CodexAdapter
