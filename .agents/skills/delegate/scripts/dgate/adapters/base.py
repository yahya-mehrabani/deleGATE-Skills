"""Agent Adapter contract and registry.

An adapter encapsulates all provider- and CLI-specific behavior (spec 7.4):
identity, discovery, capability descriptor, command construction, output
parsing, error classification, and cancellation support.

Capability descriptors are version-aware and honest: any capability that
cannot be verified against the installed CLI remains `unknown`.
"""

import shutil
import subprocess

from ..errors import ValidationError
from ..security import DEFAULT_ENV_ALLOWLIST

# Probe timeout for version/auth checks during discovery.
PROBE_TIMEOUT_SECONDS = 15

CAPABILITY_UNKNOWN = "unknown"


class BaseAdapter(object):
    id = None
    display_name = None
    adapter_version = "1.0"
    executable_names = []
    # Documented CLI interface this adapter targets. Recorded in discovery
    # output so users can see which interface version each adapter encodes.
    documented_cli = None

    # ---- capability descriptor -------------------------------------------

    def capabilities(self):
        """Static capability claims. Values: bool, 'supported'/'unsupported', 'unknown'."""
        return {
            "headless": True,
            "structured_output": CAPABILITY_UNKNOWN,
            "model_selection": CAPABILITY_UNKNOWN,
            "effort_selection": CAPABILITY_UNKNOWN,
            "cancellation": CAPABILITY_UNKNOWN,
            "authentication_check": CAPABILITY_UNKNOWN,
            "permission_flags": CAPABILITY_UNKNOWN,
            "session_continuation": CAPABILITY_UNKNOWN,
            "stdin_prompt": CAPABILITY_UNKNOWN,
        }

    def herdr_kind(self):
        """Herdr agent kind for this CLI, or None when unsupported/unknown.

        Herdr execution requires a verified kind mapping; adapters must not
        guess one. The pane-API lifecycle runs the adapter's headless argv
        inside a delegate-created workspace, so this hook is reserved for a
        future herdr agent-kind integration and stays None by default.
        """
        return None

    def limitations(self):
        return []

    def effort_mapping(self):
        """Canonical effort -> provider-specific value. Missing keys unsupported."""
        return {}

    def known_models(self):
        """Model IDs documented for this CLI. Empty means unknown."""
        return []

    def auth_probe_argv(self):
        """argv that reports authentication status, or None when unsupported."""
        return None

    def version_probe_argv(self):
        return [self._resolve_executable() or self.executable_names[0], "--version"]

    # ---- discovery ---------------------------------------------------------

    def find_executable(self):
        for name in self.executable_names:
            path = shutil.which(name)
            if path:
                return path
        return None

    def _resolve_executable(self):
        return self.find_executable()

    def discover(self):
        executable = self.find_executable()
        descriptor = {
            "id": self.id,
            "display_name": self.display_name,
            "adapter_version": self.adapter_version,
            "documented_cli": self.documented_cli,
            "installed": executable is not None,
            "executable": executable,
            "version": CAPABILITY_UNKNOWN,
            "authenticated": CAPABILITY_UNKNOWN,
            "capabilities": self.capabilities(),
            "effort_mapping": self.effort_mapping(),
            "known_models": self.known_models(),
            "limitations": self.limitations(),
        }
        if executable is None:
            return descriptor
        descriptor["version"] = self._probe_version(executable)
        if self.auth_probe_argv():
            descriptor["authenticated"] = self._probe_auth(executable)
        return descriptor

    def _probe_version(self, executable):
        try:
            proc = subprocess.run(
                self.version_probe_argv(), capture_output=True, text=True,
                timeout=PROBE_TIMEOUT_SECONDS,
            )
            return (proc.stdout or proc.stderr).strip().splitlines()[0][:200] \
                if (proc.stdout or proc.stderr).strip() else CAPABILITY_UNKNOWN
        except (subprocess.TimeoutExpired, OSError):
            return CAPABILITY_UNKNOWN

    def _probe_auth(self, executable):
        try:
            proc = subprocess.run(
                [executable] + self.auth_probe_argv()[1:], capture_output=True,
                text=True, timeout=PROBE_TIMEOUT_SECONDS,
            )
            return self.interpret_auth(proc.returncode, proc.stdout, proc.stderr)
        except (subprocess.TimeoutExpired, OSError):
            return CAPABILITY_UNKNOWN

    def interpret_auth(self, returncode, stdout, stderr):
        """Override in adapters with a documented auth probe."""
        return CAPABILITY_UNKNOWN

    # ---- execution ---------------------------------------------------------

    def validate_request(self, execution, config):
        """Validate model/effort selection against adapter knowledge.

        Returns (warnings, errors). Config-allowlist validation happens in the
        orchestrator; this checks adapter-documented capabilities only.
        """
        warnings, errors = [], []
        model = execution.get("requested_model")
        effort = execution.get("requested_effort")
        if model and self.known_models() and model not in self.known_models():
            warnings.append(
                "model %r is not in the adapter's documented model list for %s"
                % (model, self.id))
        if effort:
            if effort not in self.effort_mapping():
                errors.append(
                    "effort %r is not supported by adapter %s (supported: %s)"
                    % (effort, self.id, ", ".join(sorted(self.effort_mapping())) or "none"))
        return warnings, errors

    def build_command(self, execution, prompt_file, config):
        """Construct argv for one execution. Must be overridden by adapters.

        `prompt_file` is a readable file containing the composed prompt.
        """
        raise ValidationError(
            "adapter %s cannot build commands (capability not implemented)" % self.id)

    def extra_environment(self, execution):
        """Additional explicitly-authorized environment variables."""
        return {}

    def parse_output(self, stdout, stderr, exit_code, execution):
        """Interpret process output.

        Returns dict: {status, summary, findings, errors, effective_model,
        effective_effort}. status in completed|failed|blocked|unknown.
        """
        raise ValidationError(
            "adapter %s cannot parse output (capability not implemented)" % self.id)

    def classify_error(self, exit_code, stderr):
        """Map a failed process to a failure class (spec 16.4)."""
        text = (stderr or "").lower()
        if "auth" in text or "login" in text or "unauthorized" in text or "api key" in text:
            return "authentication_failure"
        if "permission" in text or "denied" in text:
            return "permission_denied"
        return "process_crash"

    def cancellation_support(self):
        return CAPABILITY_UNKNOWN


# ---------------------------------------------------------------- registry ---

_REGISTRY = {}


def register(adapter_cls):
    _REGISTRY[adapter_cls.id] = adapter_cls()
    return adapter_cls


def get_adapter(agent_id):
    if not _REGISTRY:
        build_registry()
    if agent_id not in _REGISTRY:
        raise ValidationError(
            "unknown agent %r (known agents: %s)" % (agent_id, ", ".join(sorted(_REGISTRY))))
    return _REGISTRY[agent_id]


def all_adapters():
    return dict(_REGISTRY)


def build_registry():
    # Import side effects register every built-in adapter.
    from . import claude as _claude  # noqa: F401
    from . import codex as _codex  # noqa: F401
    from . import opencode as _opencode  # noqa: F401
    from . import gemini as _gemini  # noqa: F401
    from . import antigravity as _antigravity  # noqa: F401
    from . import mock as _mock  # noqa: F401
    return _REGISTRY


def discover_agents(include_unsupported=False):
    """Discover all supported agents and their capability descriptors."""
    build_registry()
    found = []
    for agent_id in sorted(_REGISTRY):
        descriptor = _REGISTRY[agent_id].discover()
        if include_unsupported or descriptor["installed"]:
            found.append(descriptor)
    return found
