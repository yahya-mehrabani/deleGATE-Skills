"""Gemini CLI adapter.

Command construction is based on Gemini CLI's documented non-interactive
mode: ``gemini -p "<prompt>"``. Model via ``-m``. Output-format and
reasoning-effort support vary by version and remain conservative here.
"""

from .base import BaseAdapter


class GeminiAdapter(BaseAdapter):
    id = "gemini"
    display_name = "Gemini CLI"
    adapter_version = "1.0"
    executable_names = ["gemini"]
    headless = True
    structured_output = "unknown"
    cancellation = "supported"
    model_selection = "supported"
    effort_supported = False
    effort_map = {}
    auth_check = "unavailable"
    prompt_mode = "argv"
    limitations = [
        "structured output flag support depends on installed CLI version",
        "no verified reasoning-effort argument",
    ]

    def build_command(self, prompt, model=None, effort=None, extra_args=None):
        if effort is not None:
            raise ValueError(
                "agent 'gemini' has no verified reasoning-effort argument; "
                "refusing rather than dropping the requested effort"
            )
        argv = ["gemini", "-p"]
        if model:
            argv = ["gemini", "-m", str(model), "-p"]
        if extra_args:
            argv += list(extra_args)
        argv.append(prompt)
        return argv, "argv"


AdapterClass = GeminiAdapter
