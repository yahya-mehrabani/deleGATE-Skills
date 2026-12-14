"""OpenCode adapter.

Command construction is based on OpenCode's documented headless interface:
``opencode run "<prompt>"``. Model via ``--model provider/model``. Structured
output and reasoning-effort selection are not established for the general
case and therefore remain unknown/unsupported until verified against the
installed CLI.
"""

from .base import BaseAdapter


class OpenCodeAdapter(BaseAdapter):
    id = "opencode"
    display_name = "OpenCode"
    adapter_version = "1.0"
    executable_names = ["opencode"]
    headless = True
    structured_output = "unknown"
    cancellation = "supported"
    model_selection = "supported"
    effort_supported = False
    effort_map = {}
    auth_check = "unavailable"
    prompt_mode = "argv"
    limitations = [
        "output is plain text unless the installed CLI proves otherwise",
        "no verified reasoning-effort argument",
    ]

    def build_command(self, prompt, model=None, effort=None, extra_args=None):
        if effort is not None:
            raise ValueError(
                "agent 'opencode' has no verified reasoning-effort argument; "
                "refusing rather than dropping the requested effort"
            )
        argv = ["opencode", "run"]
        if model:
            argv += ["--model", str(model)]
        if extra_args:
            argv += list(extra_args)
        argv.append(prompt)
        return argv, "argv"


AdapterClass = OpenCodeAdapter
