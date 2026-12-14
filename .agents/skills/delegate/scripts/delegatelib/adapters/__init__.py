"""Agent Adapter contract and registry.

Every adapter encapsulates ALL provider-specific behavior: discovery, version
detection, capabilities, auth, command construction, output parsing, error
classification, cancellation. Nothing in the runtime or scheduler may contain
provider-specific logic.

Capability policy (spec §7.5): capabilities that cannot be established remain
explicitly ``unknown``. Nothing is assumed supported without evidence.

Command construction below is based on each CLI's publicly documented,
non-interactive interfaces. Because CLI flags evolve, adapters validate the
installed CLI at runtime (``probe()`` records the version) and mark anything
they cannot verify as ``unknown``; they never invent arguments beyond the
documented set recorded in agents/adapters/*.md.
"""

import shutil
import subprocess


class BaseAdapter:
    id = None
    display_name = None
    adapter_version = "1.0"
    executable_names = []
    headless = "unknown"
    structured_output = "unknown"
    cancellation = "unknown"
    model_selection = "unknown"
    effort_supported = "unknown"
    effort_map = {}
    auth_check = "unavailable"
    limitations = []
    prompt_mode = "argv"

    def __init__(self):
        self._probe_cache = None

    # ------------------------------------------------------------- discovery
    def resolve_executable(self):
        for name in self.executable_names:
            path = shutil.which(name)
            if path:
                return path
        return None

    def probe(self, force=False):
        """Detect the installed CLI and its version. Safe: --version only."""
        if self._probe_cache is not None and not force:
            return self._probe_cache
        exe = self.resolve_executable()
        record = {
            "agent": self.id,
            "installed": exe is not None,
            "executable": exe,
            "version": None,
            "version_source": None,
            "probe_error": None,
            "probed_at": None,
        }
        if exe:
            try:
                completed = subprocess.run(
                    [exe, "--version"], capture_output=True, text=True, timeout=15
                )
                out = (completed.stdout or "").strip() or (completed.stderr or "").strip()
                record["version_source"] = "--version"
                if completed.returncode == 0 and out:
                    record["version"] = out.splitlines()[0][:120]
                elif out:
                    record["version"] = out.splitlines()[0][:120]
                    record["probe_error"] = f"--version exited {completed.returncode}"
                else:
                    record["probe_error"] = "--version produced no output"
            except (subprocess.TimeoutExpired, OSError) as exc:
                record["probe_error"] = f"probe failed: {exc}"
        self._probe_cache = record
        return record

    # ------------------------------------------------------------ capability
    def capability(self):
        probe = self.probe()
        installed = probe.get("installed", False)
        return {
            "id": self.id,
            "display_name": self.display_name,
            "adapter_version": self.adapter_version,
            "cli_version": probe.get("version"),
            "cli_version_source": probe.get("version_source"),
            "probe_error": probe.get("probe_error"),
            "installed": installed,
            "execution": {
                "headless": self.headless if installed else False,
                "structured_output": self.structured_output if installed else "unknown",
                "cancellation": self.cancellation if installed else "unknown",
                "prompt_mode": self.prompt_mode,
            },
            "models": {"selection": self.model_selection, "discovery": "configured"},
            "effort": {
                "supported": self.effort_supported,
                "canonical_map": dict(self.effort_map) if self.effort_map else None,
            },
            "auth": {"check": self.auth_check, "status": self.auth_status()["status"]},
            "limitations": list(self.limitations),
        }

    def auth_status(self):
        return {"status": "unknown", "method": None}

    # ------------------------------------------------------------- execution
    def build_command(self, prompt, model=None, effort=None, extra_args=None):
        """Return (argv, prompt_mode) for a headless non-interactive run."""
        raise NotImplementedError

    def effort_cli_value(self, canonical):
        if canonical is None:
            return None
        if not self.effort_map:
            raise ValueError(
                f"agent '{self.id}' does not declare a reasoning-effort mapping; "
                f"requested effort {canonical!r} cannot be applied and will NOT be silently replaced"
            )
        if canonical not in self.effort_map:
            raise ValueError(
                f"agent '{self.id}' cannot apply effort {canonical!r} "
                f"(mapped levels: {sorted(self.effort_map)})"
            )
        return self.effort_map[canonical]

    def parse_output(self, stdout, stderr, exit_code):
        """Default parse: exit code decides; summary is the output tail."""
        text = (stdout or "").strip()
        if exit_code == 0:
            status = "completed"
        else:
            status = "failed"
        return {
            "status": status,
            "summary": self._tail(text or (stderr or "")),
            "structured": False,
            "raw_ref": None,
        }

    def classify_error(self, exit_code, stderr, stdout=None):
        """Classify a failed execution. ``stdout`` is the raw standard output
        (optional, added 2026-12-14): some CLIs report authentication errors
        inside structured stdout rather than stderr (e.g. Claude Code's JSON
        result object), and honest failure classification needs it."""
        stderr_l = (stderr or "").lower()
        stdout_l = (stdout or "").lower()
        if exit_code in (126,):
            return "permission_denied"
        if exit_code == 127:
            return "startup_failure"
        auth_markers = ("not logged in", "please run /login", "auth method",
                        "authentication", "unauthorized", "invalid api key",
                        "missing api key", "api key not", "set codex_api_key")
        combined = stderr_l + "\n" + stdout_l
        if any(marker in combined for marker in auth_markers):
            return "authentication_failure"
        if "auth" in stderr_l and ("fail" in stderr_l or "login" in stderr_l or "required" in stderr_l):
            return "authentication_failure"
        if "permission" in stderr_l or "denied" in stderr_l:
            return "permission_denied"
        return "process_error"

    def _tail(self, text, limit=2000):
        text = text or ""
        if len(text) <= limit:
            return text
        return text[-limit:]

    def __repr__(self):
        return f"<Adapter {self.id}>"


ADAPTER_CLASSES = {}


def get_adapter(agent_id):
    cls = ADAPTER_CLASSES.get(agent_id)
    if cls is None:
        return None
    return cls()


def all_adapter_ids():
    return sorted(ADAPTER_CLASSES.keys())


def adapter_registry():
    return {agent_id: cls().capability() for agent_id, cls in sorted(ADAPTER_CLASSES.items())}


# Import adapter modules and register their classes (import order avoids
# circular imports: adapter modules never import this package's registry).
from . import mock as _mock  # noqa: E402
from . import claude as _claude  # noqa: E402
from . import codex as _codex  # noqa: E402
from . import opencode as _opencode  # noqa: E402
from . import gemini as _gemini  # noqa: E402
from . import antigravity as _antigravity  # noqa: E402

for _module in (_mock, _claude, _codex, _opencode, _gemini, _antigravity):
    _cls = getattr(_module, "AdapterClass", None)
    if _cls is not None:
        ADAPTER_CLASSES[_cls.id] = _cls
