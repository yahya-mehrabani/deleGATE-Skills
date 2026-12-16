"""Headless Runtime: direct CLI subprocess execution behind the shared Runtime Contract."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..common import Refused, SCHEMA_VERSION
from ..security import redact_secrets
from .base import RuntimeContract


def proc_start_time(pid: int) -> str | None:
    try:
        data = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        return data.rsplit(")", 1)[1].split()[19]
    except Exception:
        pass
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
        val = r.stdout.strip()
        return val or None
    except Exception:
        return None


def proc_alive(proc: dict[str, Any]) -> str:
    """Return 'alive', 'gone', or 'mismatch' (pid reused or inaccessible)."""
    pid = proc.get("pid")
    if not pid:
        return "gone"
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        return "mismatch"
    st = proc_start_time(int(pid))
    if st is None:
        return "alive" if not proc.get("start_time") else "mismatch"
    return "alive" if st == proc.get("start_time") else "mismatch"


def is_zombie(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0] == "Z"
    except Exception:
        return False


def terminate_process_group(proc: dict[str, Any], grace_seconds: int) -> dict[str, Any]:
    """Verify pid+start_time identity before sending SIGTERM, then SIGKILL after grace."""
    identity = proc_alive(proc)
    res: dict[str, Any] = {
        "requested": True,
        "accepted": True,
        "identity": identity,
        "termination_initiated": False,
        "term_sent": False,
        "kill_sent": False,
        "terminated": None,
        "outcome": "unknown",
    }
    if identity == "gone":
        res["terminated"] = True
        res["outcome"] = "terminated"
        return res
    if identity == "mismatch":
        res["outcome"] = "unknown"
        return res

    pgid = int(proc.get("pgid") or proc["pid"])
    try:
        os.killpg(pgid, signal.SIGTERM)
        res["termination_initiated"] = True
        res["term_sent"] = True
    except ProcessLookupError:
        res["terminated"] = True
        res["outcome"] = "terminated"
        return res

    deadline = time.time() + max(0, int(grace_seconds))
    while time.time() < deadline:
        if proc_alive(proc) != "alive" or is_zombie(int(proc["pid"])):
            res["terminated"] = True
            res["outcome"] = "terminated"
            return res
        time.sleep(0.2)

    try:
        os.killpg(pgid, signal.SIGKILL)
        res["kill_sent"] = True
    except ProcessLookupError:
        pass
    time.sleep(0.25)
    done = proc_alive(proc) != "alive" or is_zombie(int(proc["pid"]))
    res["terminated"] = done
    res["outcome"] = "terminated" if done else "termination_initiated"
    return res


class HeadlessRuntime(RuntimeContract):
    """Direct CLI execution in detached process groups."""

    runtime_id = "headless"
    display_name = "Headless CLI Runtime"

    def discover(self, cfg: dict[str, Any], env: dict[str, str] | None = None) -> dict[str, Any]:
        return self.validate_descriptor(
            {
                "schema_version": SCHEMA_VERSION,
                "id": "headless",
                "display_name": self.display_name,
                "available": True,
                "authorized": True,
                "env_ready": True,
                "capabilities": {
                    "background_execution": True,
                    "stdin_prompt": True,
                    "process_identity_tracking": True,
                    "cancellation": True,
                    "timeout_enforcement": True,
                    "interactive_prompts": False,
                },
                "limitations": [
                    "Cannot answer interactive approval prompts; CLI hangs until timeout if permissions require stdin interaction.",
                    "Process identity tracking does not survive host OS reboot (rebooted active tasks become orphaned).",
                ],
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
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        raw_log = artifacts_dir / "execution.raw.log"
        exit_file = artifacts_dir / "exit_code"
        pf_copy = artifacts_dir / "prompt.txt"
        pf_copy.write_text(prompt_text, encoding="utf-8")

        via = (adapter.get("headless") or {}).get("prompt_via", "stdin")
        stdin_fh = open(pf_copy, "r", encoding="utf-8") if via == "stdin" else None
        log_fh = open(raw_log, "ab")
        try:
            proc = subprocess.Popen(
                ["sh", "-c", '"$@"; echo $? > "$DELEGATE_EXIT_FILE"', "sh", *argv],
                stdin=stdin_fh if stdin_fh is not None else subprocess.DEVNULL,
                stdout=log_fh,
                stderr=log_fh,
                cwd=str(workdir),
                env={**env, "DELEGATE_EXIT_FILE": str(exit_file)},
                start_new_session=True,
            )
        finally:
            if stdin_fh is not None:
                stdin_fh.close()
            log_fh.close()

        time.sleep(0.05)
        try:
            pgid = os.getpgid(proc.pid) if proc.poll() is None else proc.pid
        except Exception:
            pgid = proc.pid

        safe_argv = [redact_secrets(x)[0] if len(x) < 200 else "<prompt>" for x in argv]
        return {
            "process": {
                "pid": proc.pid,
                "pgid": pgid,
                "start_time": proc_start_time(proc.pid),
                "argv": safe_argv,
                "raw_log": str(raw_log),
                "exit_file": str(exit_file),
            },
            "prompt_delivery": via,
        }

    def reconcile_status(self, execution: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
        proc = execution.get("process") or {}
        if not proc.get("pid"):
            return {"changed": False}
        exit_file = Path(proc["exit_file"]) if proc.get("exit_file") else None
        alive = proc_alive(proc)
        if alive == "alive" and is_zombie(int(proc["pid"])):
            alive = "gone"

        if exit_file and exit_file.is_file():
            try:
                code: int | None = int(exit_file.read_text(encoding="utf-8").strip())
            except ValueError:
                code = None
            if code == 0:
                return {
                    "changed": True,
                    "status": "completed",
                    "exit_code": code,
                    "note": "process exited 0 (unverified)",
                    "finding": "finished",
                }
            return {
                "changed": True,
                "status": "failed",
                "exit_code": code,
                "error": f"process exited with code {code}",
                "note": f"process exited {code}",
                "finding": "finished",
            }

        if alive == "alive":
            started = execution.get("started_at")
            if started:
                try:
                    t0 = datetime.fromisoformat(started)
                    timeout_s = int(execution.get("timeout_seconds") or cfg["execution"]["timeout_seconds"])
                    if (datetime.now(timezone.utc) - t0).total_seconds() > timeout_s:
                        grace = int(cfg["execution"].get("kill_grace_seconds", 10))
                        term_res = terminate_process_group(proc, grace)
                        return {
                            "changed": True,
                            "status": "timed_out",
                            "cancel": {"reason": "timeout", **term_res},
                            "note": f"timeout after {timeout_s}s; termination outcome: {term_res['outcome']}",
                            "finding": "timed_out",
                            "timeout_event": True,
                        }
                except ValueError:
                    pass
            return {"changed": False}

        return {
            "changed": True,
            "status": "orphaned",
            "warning": f"process {alive} with no exit record; execution outcome unknown",
            "note": f"process {alive}, no exit record",
            "finding": "orphaned",
        }

    def read_output(self, execution: dict[str, Any], tail_bytes: int = 8192) -> tuple[str, bool]:
        raw = Path((execution.get("process") or {}).get("raw_log", ""))
        if not raw.is_file():
            return "", False
        data = raw.read_bytes()
        truncated = len(data) > tail_bytes
        return data[-tail_bytes:].decode("utf-8", errors="replace"), truncated

    def cancel(self, execution: dict[str, Any], grace_seconds: int, reason: str) -> dict[str, Any]:
        proc = execution.get("process") or {}
        res = terminate_process_group(proc, grace_seconds)
        res["reason"] = reason
        return res

    def cleanup_runtime_resources(self, execution: dict[str, Any], *, approved: str | None = None) -> dict[str, Any]:
        return {"cleaned": [], "kept": [], "note": "headless runtime uses worktree cleanup only"}
