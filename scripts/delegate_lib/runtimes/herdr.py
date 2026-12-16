"""Herdr Runtime: independent terminal-pane orchestration implementing the shared Runtime Contract."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..common import Refused, SCHEMA_VERSION
from .base import RuntimeContract

HERDR_STATE_MAP = {
    "working": "running",
    "idle": "running",  # idle does NOT prove completion of task or background subagents
    "blocked": "blocked",
    "done": "completed",  # completed still requires independent verification
    "unknown": None,
}


def _herdr_bin() -> str | None:
    return shutil.which(os.environ.get("DELEGATE_HERDR_BIN", "herdr"))


def _run_herdr(args: list[str], *, timeout: int = 20) -> tuple[int, Any, str]:
    exe = _herdr_bin()
    if not exe:
        raise Refused("herdr binary not found in PATH")
    if not args:
        raise Refused("safety rule: refusing to execute bare `herdr` (would launch interactive TUI)")
    proc = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout)
    parsed: Any = None
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            parsed = proc.stdout.strip()
    return proc.returncode, parsed, (proc.stderr or "").strip()


class HerdrRuntime(RuntimeContract):
    """Drives interactive agents inside Herdr workspaces/tabs/panes with strict safety invariants."""

    runtime_id = "herdr"
    display_name = "Herdr Terminal Runtime"

    def discover(self, cfg: dict[str, Any], env: dict[str, str] | None = None) -> dict[str, Any]:
        src_env = env if env is not None else os.environ
        exe = _herdr_bin()
        authorized = bool((cfg.get("herdr") or {}).get("enabled")) or cfg.get("runtime") == "herdr"
        env_ready = src_env.get("HERDR_ENV") == "1"
        server_running = False
        limitations: list[str] = []

        if not exe:
            limitations.append("herdr executable is not installed on PATH.")
        if not authorized:
            limitations.append("Herdr requires explicit opt-in (herdr.enabled: true or runtime: herdr).")
        if not env_ready:
            limitations.append("HERDR_ENV=1 is required to control the current Herdr session.")
        if exe and env_ready:
            rc, data, err = _run_herdr(["status", "--json"], timeout=10)
            if rc == 0 and isinstance(data, dict):
                server_running = bool((data.get("server") or {}).get("running"))
                if not server_running:
                    limitations.append("Herdr server is not running (`herdr status --json` reported running=false).")
            else:
                limitations.append(f"`herdr status --json` failed (exit {rc}): {err or 'unknown error'}")

        available = bool(exe and env_ready and server_running)
        return self.validate_descriptor(
            {
                "schema_version": SCHEMA_VERSION,
                "id": "herdr",
                "display_name": self.display_name,
                "available": available,
                "authorized": authorized,
                "env_ready": env_ready,
                "capabilities": {
                    "background_execution": True,
                    "pane_isolation": True,
                    "focus_preservation": True,
                    "interactive_prompts": True,
                    "cancellation": True,
                    "lifecycle_states": True,
                },
                "limitations": limitations,
            }
        )

    def submit(
        self,
        execution: dict[str, Any],
        adapter: dict[str, Any],
        argv: list[str],
        prompt_text: str,
        prompt_file: Path,
        workdir: Path,
        env: dict[str, str],
        artifacts_dir: Path,
    ) -> dict[str, Any]:
        if os.environ.get("HERDR_ENV") != "1":
            raise Refused("HERDR_ENV=1 is required to control the current Herdr session")
        herdr_kind = adapter.get("herdr_kind")
        if not herdr_kind:
            raise Refused(f"adapter {adapter['id']} has no supported Herdr agent kind")

        artifacts_dir.mkdir(parents=True, exist_ok=True)
        (artifacts_dir / "prompt.txt").write_text(prompt_text, encoding="utf-8")

        # 1. Inspect caller pane layout to choose sensible split direction (right vs down).
        direction = "right"
        pane_id_env = os.environ.get("HERDR_PANE_ID")
        if pane_id_env:
            rc, layout_data, _ = _run_herdr(["pane", "layout", "--pane", pane_id_env], timeout=10)
            if rc == 0 and isinstance(layout_data, dict):
                res = layout_data.get("result") or {}
                width = res.get("cols") or res.get("width") or 120
                height = res.get("rows") or res.get("height") or 40
                if isinstance(width, int) and isinstance(height, int) and width < height * 2:
                    direction = "down"

        # 2. Split sibling pane in caller context with --no-focus and explicit cwd.
        split_args = ["pane", "split", "--current", "--direction", direction, "--cwd", str(workdir), "--no-focus"]
        rc, split_data, split_err = _run_herdr(split_args, timeout=15)
        if rc != 0 or not isinstance(split_data, dict):
            raise Refused(f"herdr pane split failed: {split_err or split_data}")

        pane_obj = ((split_data.get("result") or {}).get("pane")) or {}
        pane_id = pane_obj.get("pane_id")
        if not pane_id:
            raise Refused("herdr pane split returned no .result.pane.pane_id; refusing to invent an ID")

        # Unique Herdr agent name matching ^[a-z][a-z0-9_-]{0,31}$
        short_hex = execution["execution_id"].rsplit("-", 1)[-1][:8]
        agent_name = f"del-{adapter['id'][:8]}-{short_hex}".lower()[:32]

        # 3. Start agent inside the created pane.
        start_args = ["agent", "start", agent_name, "--kind", herdr_kind, "--pane", pane_id]
        rc, _, start_err = _run_herdr(start_args, timeout=35)
        if rc != 0:
            raise Refused(
                f"herdr agent start failed in pane {pane_id} (pane kept for inspection): {start_err}",
                details={"pane_id": pane_id, "agent_name": agent_name},
            )

        # 4. Submit prompt carefully. A timeout/error does NOT prove prompt wasn't delivered.
        rc, prompt_data, prompt_err = _run_herdr(["agent", "prompt", agent_name, prompt_text], timeout=25)
        submission_uncertain = rc != 0
        runtime_ref = {
            "pane_id": pane_id,
            "workspace_id": pane_obj.get("workspace_id") or os.environ.get("HERDR_WORKSPACE_ID"),
            "tab_id": pane_obj.get("tab_id") or os.environ.get("HERDR_TAB_ID"),
            "agent_name": agent_name,
            "delegate_created_pane": True,
            "submission_uncertain": submission_uncertain,
            "raw_log": str(artifacts_dir / "execution.raw.log"),
        }
        if submission_uncertain:
            runtime_ref["submit_error"] = prompt_err or str(prompt_data)
        return {
            "runtime_ref": runtime_ref,
            "prompt_delivery": "herdr_agent_prompt",
            "submission_uncertain": submission_uncertain,
        }

    def reconcile_status(self, execution: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
        ref = execution.get("runtime_ref") or {}
        target = ref.get("agent_name") or ref.get("pane_id")
        if not target or os.environ.get("HERDR_ENV") != "1":
            return {"changed": False}
        rc, data, err = _run_herdr(["agent", "get", target], timeout=10)
        if rc != 0:
            return {
                "changed": False,
                "warning": f"herdr agent get {target} failed ({err}); keeping state unchanged rather than assuming exit",
            }
        agent_info = (data.get("result") or {}).get("agent") if isinstance(data, dict) else None
        if not isinstance(agent_info, dict):
            agent_info = data.get("result") if isinstance(data, dict) else {}
        herdr_state = (agent_info or {}).get("status") or (agent_info or {}).get("state") or "unknown"
        mapped = HERDR_STATE_MAP.get(herdr_state)

        # Capture transcript snapshot passively to raw log when possible
        raw_log_path = ref.get("raw_log")
        if raw_log_path:
            r_rc, r_data, _ = _run_herdr(["agent", "read", target, "--source", "recent-unwrapped", "--lines", "200"], timeout=10)
            if r_rc == 0:
                text = (
                    (r_data.get("result") or {}).get("text")
                    if isinstance(r_data, dict)
                    else str(r_data or "")
                )
                if text:
                    Path(raw_log_path).write_text(text, encoding="utf-8")

        if mapped is None:
            return {"changed": False, "note": f"herdr reported state={herdr_state}"}

        if mapped != execution["status"]:
            return {
                "changed": True,
                "status": mapped,
                "note": f"herdr state {herdr_state} -> {mapped}",
                "finding": f"herdr_{herdr_state}",
            }

        # Check execution timeout if still running
        started = execution.get("started_at")
        if mapped == "running" and started:
            try:
                t0 = datetime.fromisoformat(started)
                timeout_s = int(execution.get("timeout_seconds") or cfg["execution"]["timeout_seconds"])
                if (datetime.now(timezone.utc) - t0).total_seconds() > timeout_s:
                    cancel_res = self.cancel(execution, int(cfg["execution"].get("kill_grace_seconds", 10)), "timeout")
                    return {
                        "changed": True,
                        "status": "timed_out",
                        "cancel": {"reason": "timeout", **cancel_res},
                        "note": f"herdr timeout after {timeout_s}s",
                        "finding": "timed_out",
                        "timeout_event": True,
                    }
            except ValueError:
                pass
        return {"changed": False}

    def read_output(self, execution: dict[str, Any], tail_bytes: int = 8192) -> tuple[str, bool]:
        ref = execution.get("runtime_ref") or {}
        target = ref.get("agent_name") or ref.get("pane_id")
        if target and os.environ.get("HERDR_ENV") == "1":
            rc, data, _ = _run_herdr(["agent", "read", target, "--source", "recent-unwrapped", "--lines", "200"], timeout=10)
            if rc == 0:
                text = (data.get("result") or {}).get("text") if isinstance(data, dict) else str(data or "")
                if isinstance(text, str):
                    if ref.get("raw_log"):
                        Path(ref["raw_log"]).write_text(text, encoding="utf-8")
                    encoded = text.encode("utf-8", errors="replace")
                    return encoded[-tail_bytes:].decode("utf-8", errors="replace"), len(encoded) > tail_bytes
        raw = Path(ref.get("raw_log", ""))
        if raw.is_file():
            data_b = raw.read_bytes()
            return data_b[-tail_bytes:].decode("utf-8", errors="replace"), len(data_b) > tail_bytes
        return "", False

    def cancel(self, execution: dict[str, Any], grace_seconds: int, reason: str) -> dict[str, Any]:
        ref = execution.get("runtime_ref") or {}
        target = ref.get("agent_name") or ref.get("pane_id")
        if not target or os.environ.get("HERDR_ENV") != "1":
            return {
                "requested": True,
                "accepted": False,
                "termination_initiated": False,
                "terminated": None,
                "outcome": "unknown",
                "reason": reason,
            }
        rc, _, err = _run_herdr(["agent", "send-keys", target, "ctrl+c"], timeout=10)
        if rc != 0:
            return {
                "requested": True,
                "accepted": False,
                "termination_initiated": False,
                "terminated": None,
                "outcome": "unknown",
                "reason": reason,
                "error": err,
            }
        # Inspect post-signal status rather than assuming termination succeeded
        g_rc, g_data, _ = _run_herdr(["agent", "get", target], timeout=10)
        state = None
        if g_rc == 0 and isinstance(g_data, dict):
            ag = (g_data.get("result") or {}).get("agent") or (g_data.get("result") or {})
            state = ag.get("status") or ag.get("state")
        terminated = True if state == "done" else None
        return {
            "requested": True,
            "accepted": True,
            "termination_initiated": True,
            "terminated": terminated,
            "outcome": "terminated" if terminated else "termination_initiated",
            "observed_herdr_state": state,
            "reason": reason,
        }

    def cleanup_runtime_resources(self, execution: dict[str, Any], *, approved: str | None = None) -> dict[str, Any]:
        ref = execution.get("runtime_ref") or {}
        pane_id = ref.get("pane_id")
        if not pane_id:
            return {"cleaned": [], "kept": []}
        if not ref.get("delegate_created_pane"):
            if not approved:
                return {
                    "cleaned": [],
                    "kept": [{"pane_id": pane_id, "reason": "user-owned or external pane; requires explicit approval"}],
                }
        if os.environ.get("HERDR_ENV") != "1":
            return {
                "cleaned": [],
                "kept": [{"pane_id": pane_id, "reason": "HERDR_ENV=1 not set; cannot close pane"}],
            }
        rc, _, err = _run_herdr(["pane", "close", pane_id], timeout=10)
        if rc == 0:
            return {"cleaned": [pane_id], "kept": []}
        return {"cleaned": [], "kept": [{"pane_id": pane_id, "reason": err or f"pane close exited {rc}"}]}
