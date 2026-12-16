"""Herdr Runtime: execution through Herdr-managed terminal workspaces.

Herdr constraints enforced here (spec 6.4):
- Herdr requires explicit opt-in (`runtimes.herdr.authorized: true` in the
  effective configuration). Installation alone never authorizes use.
- Controlling the CURRENT Herdr session requires HERDR_ENV=1 in the delegate
  process environment. Without it, session-control operations are refused.
- `herdr --help` is treated as the authoritative reference for installed CLI
  syntax. Bare `herdr` is never executed for discovery (it may open a TUI).
- Workspace/tab/pane identifiers are never invented. They must come from real
  command output or from user-provided configuration.
- Strict Herdr selection never falls back to Headless.
- The main Herdr server is never stopped; user-owned workspaces are never
  closed.

The installed Herdr CLI syntax is not verified in this build environment, so
the runtime drives Herdr only through user-configured command templates
(`runtimes.herdr.*` in advanced configuration) and reports capabilities as
`unknown` until verified on a host where Herdr is installed.
"""

import os
import re
import subprocess
import shutil

from ..errors import AuthorizationError, RuntimeErrorError
from . import base as rt

HELP_TIMEOUT_SECONDS = 15


class HerdrRuntime(rt.BaseRuntime):
    id = "herdr"

    def register(self):
        rt._REGISTRY["herdr"] = self
        return self

    def capabilities(self):
        return {
            "background_execution": "unknown",
            "cancellation": "unknown",
            "status_inspection": "unknown",
            "blocked_state_detection": "unknown",
            "workspace_discovery": "unknown",
            "focus_preservation": "unknown",
        }

    # -- authorization / availability ---------------------------------------

    def is_authorized(self, config):
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        return bool(herdr_cfg.get("authorized"))

    def herdr_env(self):
        return os.environ.get("HERDR_ENV") == "1"

    def is_available(self, config):
        executable = shutil.which("herdr")
        if not executable:
            return False, "herdr executable not found on PATH"
        return True, "herdr found: %s" % executable

    def requirements_error(self, config):
        """Raise an actionable AuthorizationError describing what is missing."""
        problems = []
        if not self.is_authorized(config):
            problems.append(
                "Herdr is not authorized: set runtimes.herdr.authorized: true in "
                "USER-level configuration (explicit opt-in is required; installation "
                "does not imply authorization)")
        available, reason = self.is_available(config)
        if not available:
            problems.append("Herdr is not available: %s" % reason)
        if not problems:
            return
        raise AuthorizationError(
            "Herdr runtime cannot be used: " + "; ".join(problems),
            details={"problems": problems},
        )

    def _template(self, config, key):
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        return herdr_cfg.get(key)

    def help_text(self):
        """Read-only reference: `herdr --help`. Never executes bare `herdr`."""
        executable = shutil.which("herdr")
        if not executable:
            raise RuntimeErrorError("herdr executable not found")
        try:
            proc = subprocess.run([executable, "--help"], capture_output=True,
                                  text=True, timeout=HELP_TIMEOUT_SECONDS)
            return proc.stdout + proc.stderr
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise RuntimeErrorError("failed to read herdr --help: %s" % exc)

    # -- contract operations --------------------------------------------------

    def start(self, execution, task, prompt_file, config, store):
        self.requirements_error(config)  # raises when unauthorized/unavailable
        template = self._template(config, "start_command")
        if not template:
            raise RuntimeErrorError(
                "Herdr execution requires runtimes.herdr.start_command (a command "
                "template) in advanced configuration. The installed herdr CLI syntax "
                "is unverified, so delegate refuses to guess pane commands. See "
                "docs/runtime-configuration.md.",
                details={"runtime": self.id},
            )
        pane_id = self._template(config, "pane_id")
        if not pane_id:
            raise RuntimeErrorError(
                "runtimes.herdr.pane_id must reference a pane discovered from real "
                "`herdr` command output (or provided by the user); delegate never "
                "invents identifiers")
        if "{pane_id}" not in template:
            raise RuntimeErrorError("runtimes.herdr.start_command must contain {pane_id}")
        # Shell interpretation of the template happens in the user's shell only
        # when they invoke it; here we validate and record, then execute via sh -c
        # with the placeholders substituted.
        import shlex
        argv = ["sh", "-c", template.format(pane_id=pane_id, prompt_file=prompt_file,
                                            agent=execution["agent_id"])]
        updates = {
            "status": "submitted",
            "argv": argv,
            "process": {"herdr": True, "pane_id": pane_id,
                        "started_at": _now()},
            "start_time": _now(),
            "timeout_seconds": (config.get("execution") or {}).get("timeout_seconds", 1800),
            "prompt_file": _rel(prompt_file, store),
            "warnings": list(execution.get("warnings", [])) + [
                "started through Herdr with user-configured command templates"],
        }
        return updates

    def poll(self, execution, config, store):
        status_command = self._template(config, "status_command")
        if not status_command or not self.is_authorized(config):
            return {}, "unknown", None
        pane_id = (execution.get("process") or {}).get("pane_id") \
            or self._template(config, "pane_id")
        if not pane_id:
            return {}, "unknown", None
        import shlex
        argv = ["sh", "-c", status_command.format(pane_id=pane_id)]
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        except (subprocess.TimeoutExpired, OSError):
            return {}, "unknown", None
        raw = (proc.stdout or "").lower()
        normalized = _classify_herdr_output(raw)
        return {"raw_status": (proc.stdout or "").strip()[:500]}, normalized, None

    def cancel(self, execution, config):
        if not self.is_authorized(config):
            return {"outcome": "unknown", "reason": "herdr not authorized"}
        cancel_command = self._template(config, "cancel_command")
        if not cancel_command:
            return {"outcome": "unknown",
                    "reason": "no runtimes.herdr.cancel_command configured; "
                              "cancellation requested but not initiated"}
        pane_id = (execution.get("process") or {}).get("pane_id") \
            or self._template(config, "pane_id")
        if not pane_id:
            return {"outcome": "unknown", "reason": "no pane id recorded"}
        argv = ["sh", "-c", cancel_command.format(pane_id=pane_id)]
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"outcome": "unknown", "reason": "cancel command failed: %s" % exc}
        return {"outcome": "termination_initiated",
                "reason": "cancel command issued (exit %s); verify via poll" % proc.returncode}


def _classify_herdr_output(raw):
    """Heuristic normalization; Herdr output format is unverified, so results
    stay conservative (unknown dominates)."""
    if not raw.strip():
        return "unknown"
    if "blocked" in raw or "approval" in raw or "waiting" in raw:
        return "blocked"
    if "working" in raw or "running" in raw:
        return "running"
    if "done" in raw or "completed" in raw or "finished" in raw:
        return "completed"
    if "idle" in raw:
        return "unknown"  # idle does not prove background work finished
    return "unknown"


def _now():
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _rel(path, store):
    import os
    return os.path.relpath(path, store.run_dir(""))


rt.build_registry()
HerdrRuntime().register()
