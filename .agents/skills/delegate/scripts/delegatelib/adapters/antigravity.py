"""Antigravity adapter.

Antigravity's CLI surface for non-interactive execution is not yet a stable,
documented contract. The adapter exists so discovery can report the agent,
but every execution capability is ``unknown``: attempting to execute with it
fails with an explicit limitation report instead of a guessed command line.
This follows spec §7.5 — unknown capabilities are never assumed to exist.
"""

from .base import BaseAdapter


class AntigravityAdapter(BaseAdapter):
    id = "agy"
    display_name = "Google Antigravity"
    adapter_version = "1.0"
    executable_names = ["agy", "antigravity"]
    headless = "unknown"
    structured_output = "unknown"
    cancellation = "unknown"
    model_selection = "unknown"
    effort_supported = "unknown"
    effort_map = {}
    auth_check = "unavailable"
    prompt_mode = "argv"
    limitations = [
        "no stable documented non-interactive CLI interface at adapter authoring time",
        "execution attempts fail with an explicit limitation report",
        "update this adapter after validating the installed CLI's actual interface",
    ]

    def build_command(self, prompt, model=None, effort=None, extra_args=None):
        raise NotImplementedError(
            "agent 'agy' (Antigravity): no verified non-interactive command "
            "construction is available; refusing to guess CLI arguments. "
            "Report: adapter capability unknown, execution not attempted."
        )


AdapterClass = AntigravityAdapter
