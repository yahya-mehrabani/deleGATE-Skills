"""Herdr Runtime: conservative help-driven integration, no guessed identifiers."""
from __future__ import annotations
import os
import re
import shutil
import subprocess
from typing import Any
from .base import Runtime
from ..errors import AuthorizationError, RuntimeUnavailable

class HerdrRuntime(Runtime):
    runtime_id = "herdr"
    def __init__(self, config: dict[str, Any], store, explicit_selection: bool = False):
        self.config, self.store = config, store
        self.explicit_selection = explicit_selection
        self.executable = shutil.which("herdr")
        self.help_text = ""
        self.subcommands: set[str] = set()
        self.options: set[str] = set()
        self.official_skill = self._find_official_skill()

    @staticmethod
    def _find_official_skill():
        from pathlib import Path
        candidates = [
            Path.home() / ".agents" / "skills" / "herdr" / "SKILL.md",
            Path.home() / ".claude" / "skills" / "herdr" / "SKILL.md",
            Path.home() / ".config" / "herdr" / "SKILL.md",
        ]
        for path in candidates:
            if path.is_file(): return str(path)
        return None

    def _authorized(self) -> bool:
        # Strict `runtime: herdr` / `--runtime herdr` is an explicit opt-in.
        # Auto-selection requires user-level herdr_opt_in; repository config alone cannot set it.
        if not (self.explicit_selection or self.config.get("security", {}).get("herdr_opt_in", False)):
            return False
        # When running inside a Herdr session, current-session control is gated by HERDR_ENV=1.
        if "HERDR_ENV" in os.environ and os.environ.get("HERDR_ENV") != "1":
            return False
        return True

    def discover(self) -> dict[str, Any]:
        if not self._authorized():
            return {"id": self.runtime_id, "available": False, "authorized": False, "compatible": False,
                    "capabilities": {"workspace_discovery": "unknown", "start": "unsupported", "status": "unsupported", "cancel": "unsupported"},
                    "limitations": ["Herdr requires explicit opt-in; current-session control additionally requires HERDR_ENV=1"]}
        if not self.executable:
            return {"id": self.runtime_id, "available": False, "authorized": True, "compatible": False,
                    "capabilities": {"workspace_discovery": "unknown", "start": "unsupported", "status": "unsupported", "cancel": "unsupported"},
                    "limitations": ["herdr executable is not installed"]}
        # Never invoke bare `herdr`: it may open an interactive TUI.
        try:
            result = subprocess.run([self.executable, "--help"], capture_output=True, text=True, timeout=8, check=False,
                                    stdin=subprocess.DEVNULL, env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", ""), "LANG": "C"})
            self.help_text = (result.stdout or "") + "\n" + (result.stderr or "")
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"id": self.runtime_id, "available": False, "authorized": True, "compatible": False,
                    "capabilities": {"workspace_discovery": "unknown", "start": "unknown", "status": "unknown", "cancel": "unknown"},
                    "limitations": [f"Safe herdr --help probe failed: {type(exc).__name__}"]}
        self.options = set(re.findall(r"--[a-zA-Z0-9][a-zA-Z0-9-]*", self.help_text))
        self.subcommands = set(re.findall(r"(?m)^\s{2,}([a-z][a-z0-9-]+)\s{2,}", self.help_text))
        capabilities = {"workspace_discovery": "unknown", "start": "unknown", "status": "unknown", "cancel": "unknown", "background_no_focus": "supported" if "--no-focus" in self.options else "unknown"}
        limitations = []
        if not self.official_skill:
            limitations.append("Installed official Herdr Skill instructions were not found in standard Skill locations")
        else:
            limitations.append(f"Official Herdr Skill instructions found at {self.official_skill}; host should load and follow them before controlling sessions")
        limitations.append("Herdr CLI syntax was inspected via --help only; no workspace/tab/pane identifiers are assumed")
        return {"id": self.runtime_id, "available": True, "authorized": True, "compatible": None,
                "capabilities": capabilities, "limitations": limitations,
                "help_options": sorted(self.options), "help_subcommands": sorted(self.subcommands)}

    def execute(self, *args, **kwargs) -> dict[str, Any]:
        capability = self.discover()
        if not capability.get("available"):
            raise RuntimeUnavailable("Herdr Runtime is unavailable or not authorized: " + "; ".join(capability.get("limitations", [])))
        # Do not invent commands, sessions, workspaces, tabs, or panes. Execution
        # stays disabled until the installed help and official Skill provide the
        # concrete command/identifier contract and a trusted command map is set.
        runtime_cfg = self.config.get("_trusted_runtime_config", {}).get("herdr", {})
        if not runtime_cfg.get("commands"):
            raise RuntimeUnavailable("Herdr is opted in and installed, but no verified command map is configured from trusted user-level settings. Load the installed official Herdr Skill and configure supported commands before execution.")
        raise RuntimeUnavailable("Configured Herdr command map requires an adapter implementation for this installed CLI version; refusing guessed session operations")

    def status(self, *args, **kwargs) -> dict[str, Any]:
        return self.discover()

    def cancel(self, *args, **kwargs) -> dict[str, Any]:
        raise RuntimeUnavailable("Herdr cancellation is not available until the installed CLI's safe cancellation command is verified")
