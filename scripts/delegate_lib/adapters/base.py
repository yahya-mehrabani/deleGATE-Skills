"""The Agent Adapter contract. Everything provider specific lives in a subclass."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

AUTH_RE = re.compile(r"(?i)not logged in|authentication required|unauthorized|invalid api key|please (run )?.{0,20}log ?in|\b401\b")
PERMISSION_RE = re.compile(r"(?i)permission denied|not permitted|sandbox(ed)? (denied|violation)|approval required")
MODEL_RE = re.compile(r"(?i)(unknown|invalid|unsupported) model|model .{0,60}not (found|supported|exist)")


class Adapter:
    id = ""
    display_name = ""
    executable = ""
    adapter_version = "1.0"
    model_needs_provider = False
    effort_map: dict = {}
    # sandbox > tool_restriction > policy > unverified. Only the first two are trusted to protect a shared tree.
    read_only_enforcement = "unverified"
    structured_output = True
    herdr_kind = ""
    herdr_effort = True
    limitations: list = []

    def __init__(self, settings: dict = None):
        self.settings = settings or {}

    # -- discovery ---------------------------------------------------------
    def resolve(self):
        return shutil.which(self.settings.get("executable") or self.executable)

    def probe(self, args: list, env: dict = None, timeout: int = 20):
        path = self.resolve()
        if not path:
            return None
        try:
            return subprocess.run([path, *args], capture_output=True, text=True, timeout=timeout, env=env,
                                  stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def version(self, env: dict = None):
        proc = self.probe(["--version"], env)
        if not proc or proc.returncode != 0:
            return None
        match = re.search(r"\d+\.\d+(\.\d+)?([\w.\-]*)?", proc.stdout or proc.stderr)
        return match.group(0) if match else None

    def auth_status(self, env: dict = None):
        """True, False, or None when the CLI offers no reliable check."""
        return None

    def capabilities(self) -> dict:
        return {
            "headless": True,
            "structured_output": self.structured_output,
            "model_selection": True,
            "effort_selection": bool(self.effort_map),
            "cancellation": "process_group",
            "read_only_enforcement": self.read_only_enforcement,
            "permission_modes": ["read_only", "workspace_write", "full"],
            "session_continuation": "session id recorded; Delegate does not resume sessions",
        }

    # -- execution ---------------------------------------------------------
    def command(self, request: dict):
        """Return (argv, stdin_text, extra_env)."""
        raise NotImplementedError

    def parse(self, stdout: str, stderr: str, exit_code, request: dict) -> dict:
        raise NotImplementedError

    def herdr_args(self, request: dict):
        """Return (native agent args, pane env) for an interactive session."""
        raise NotImplementedError

    def extra_args(self) -> list:
        return list(self.settings.get("extra_args", []))

    def classify(self, text: str, exit_code) -> str:
        if AUTH_RE.search(text or ""):
            return "authentication_failure"
        if MODEL_RE.search(text or ""):
            return "invalid_configuration"
        if PERMISSION_RE.search(text or ""):
            return "permission_denied"
        if exit_code is not None and exit_code < 0:
            return "process_crash"
        return "agent_error"


def parsed(**values) -> dict:
    result = {"final_text": "", "structured": None, "effective_model": None, "effective_effort": None,
              "usage": None, "cost_usd": None, "session_id": None, "error": None, "warnings": []}
    result.update(values)
    return result


def json_lines(text: str) -> list:
    events = []
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                events.append(value)
    return events


def last_json_object(text: str):
    try:
        value = json.loads((text or "").strip())
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        lines = json_lines(text)
        return lines[-1] if lines else None
