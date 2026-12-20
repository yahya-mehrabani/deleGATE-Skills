"""Google Antigravity adapter.

Antigravity's public headless CLI interface is not documented in a form this
adapter can rely on. The adapter therefore:

- discovers `antigravity` / `agy` executables and reports versions, but
- marks every execution capability `unknown`,
- refuses to build commands rather than guessing an interface.

This keeps the agent visible to discovery without inventing CLI behavior.
"""

from .base import BaseAdapter, CAPABILITY_UNKNOWN, register
from ..errors import ValidationError


class AntigravityAdapter(BaseAdapter):
    id = "antigravity"
    display_name = "Google Antigravity"
    adapter_version = "1.0"
    executable_names = ["antigravity", "agy"]
    documented_cli = None

    def capabilities(self):
        return {
            "headless": CAPABILITY_UNKNOWN,
            "structured_output": CAPABILITY_UNKNOWN,
            "model_selection": CAPABILITY_UNKNOWN,
            "effort_selection": CAPABILITY_UNKNOWN,
            "cancellation": CAPABILITY_UNKNOWN,
            "authentication_check": CAPABILITY_UNKNOWN,
            "permission_flags": CAPABILITY_UNKNOWN,
            "session_continuation": CAPABILITY_UNKNOWN,
            "stdin_prompt": CAPABILITY_UNKNOWN,
        }

    def limitations(self):
        return [
            "Discovery-only: no reliable public non-interactive CLI interface is "
            "documented; this adapter cannot execute tasks.",
        ]

    def effort_mapping(self):
        return {}

    def build_command(self, execution, prompt_file, config):
        raise ValidationError(
            "antigravity adapter cannot execute tasks: no verified headless CLI "
            "interface is available. Discovery-only support.",
            details={"agent": self.id},
        )

    def parse_output(self, stdout, stderr, exit_code, execution):
        raise ValidationError("antigravity adapter cannot parse output (discovery-only)")


register(AntigravityAdapter)
