"""Claude Code adapter.

Command construction is based on Claude Code's documented non-interactive
mode: ``claude -p "<prompt>" --output-format json``. Model selection via
``--model``. Claude Code does not document a reasoning-effort argument, so
effort support is reported as unsupported rather than guessed; requesting an
effort for claude is a validation error, never a silent substitution.

Capabilities that depend on the installed CLI version remain conservative.
Permission bypass flags are deliberately never used; see agents/adapters/claude.md.
"""

from .base import BaseAdapter


class ClaudeAdapter(BaseAdapter):
    id = "claude"
    display_name = "Claude Code"
    adapter_version = "1.0"
    executable_names = ["claude"]
    headless = True
    structured_output = True
    cancellation = "supported"
    model_selection = "supported"
    effort_supported = False
    effort_map = {}
    auth_check = "unavailable"
    prompt_mode = "argv"
    limitations = [
        "no documented reasoning-effort argument; effort requests are rejected rather than mapped",
        "structured output uses --output-format json; exact JSON shape depends on CLI version",
        "permission-mode escalation flags are never set automatically",
    ]

    def build_command(self, prompt, model=None, effort=None, extra_args=None):
        if effort is not None:
            raise ValueError(
                "agent 'claude' does not support reasoning-effort selection; "
                "requested effort would be silently dropped — refusing instead"
            )
        argv = ["claude", "-p", "--output-format", "json"]
        if model:
            argv += ["--model", str(model)]
        if extra_args:
            argv += list(extra_args)
        argv.append(prompt)
        return argv, "argv"

    def parse_output(self, stdout, stderr, exit_code):
        import json

        text = (stdout or "").strip()
        if not text:
            return super().parse_output(stdout, stderr, exit_code)
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            return super().parse_output(stdout, stderr, exit_code)
        if not isinstance(data, dict):
            return super().parse_output(stdout, stderr, exit_code)
        result_type = data.get("type")
        is_error = bool(data.get("is_error"))
        if result_type == "result" and not is_error and exit_code == 0:
            status = "completed"
        elif result_type == "result" and is_error:
            status = "failed"
        else:
            status = "completed" if exit_code == 0 else "failed"
        summary = data.get("result") or data.get("result_text") or ""
        return {
            "status": status,
            "summary": self._tail(summary if isinstance(summary, str) else json.dumps(summary)),
            "structured": True,
            "raw_ref": None,
            "session_id": data.get("session_id"),
            "model_observed": data.get("model"),
            "usage": data.get("usage"),
        }

    def classify_error(self, exit_code, stderr, stdout=None):
        # Claude Code reports authentication failures inside the stdout JSON
        # result object ("result": "Not logged in · Please run /login"),
        # not on stderr — surface them as authentication failures.
        text = (stdout or "").strip()
        if text:
            try:
                import json

                data = json.loads(text)
                if isinstance(data, dict) and data.get("is_error"):
                    result_text = str(data.get("result") or "").lower()
                    markers = ("not logged in", "please run /login", "authentication",
                               "invalid api key", "credit", "unauthorized")
                    if any(marker in result_text for marker in markers):
                        return "authentication_failure"
            except (json.JSONDecodeError, ValueError):
                pass
        return super().classify_error(exit_code, stderr, stdout=stdout)


AdapterClass = ClaudeAdapter
