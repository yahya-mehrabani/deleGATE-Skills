"""Independent local verification; never equates agent completion with correctness."""
from __future__ import annotations
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from .models import Verification
from .security import build_environment, redact_text
from .util import utc_now

class Verifier:
    def __init__(self, config: dict[str, Any], store):
        self.config, self.store = config, store

    def verify(self, run_id: str, task: dict[str, Any], execution: dict[str, Any], cwd: Path) -> dict[str, Any]:
        spec = task.get("verification") or {}
        commands = spec.get("commands", []) if isinstance(spec, dict) else []
        if not commands:
            record = Verification(run_id, task["task_id"], execution["execution_id"], "inconclusive", [], verifier="delegate-independent-local-verifier").to_dict()
            self.store.write_verification(run_id, task["task_id"], execution["execution_id"], record)
            return record
        evidence: list[dict[str, Any]] = []
        overall = "passed"
        timeout_default = int(spec.get("timeout_seconds", self.config.get("execution", {}).get("timeout_seconds", 1800)))
        for index, command in enumerate(commands, 1):
            if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
                evidence.append({"type": "validation", "description": f"Verification command {index} is not a non-empty argv array", "source": "orchestrator", "verified": False, "timestamp": utc_now()})
                overall = "failed"
                continue
            executable = shutil.which(command[0]) if not Path(command[0]).is_absolute() else command[0]
            if not executable:
                evidence.append({"type": "command", "description": f"Verification executable not found: {command[0]}", "source": "orchestrator", "verified": False, "command": command, "exit_code": 127, "timestamp": utc_now()})
                overall = "failed"
                continue
            timeout = int(spec.get("timeout_by_command", {}).get(str(index), timeout_default))
            started = time.monotonic()
            try:
                result = subprocess.run(command, cwd=str(cwd), env=build_environment(self.config),
                                        stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                        timeout=timeout, shell=False, check=False)
                ok = result.returncode == 0
                output = redact_text((result.stdout or "") + "\n" + (result.stderr or ""), self.config)
                evidence.append({
                    "type": "test", "description": output.strip()[-4000:] or f"Verification command {index} exited {result.returncode}",
                    "source": "orchestrator", "verified": ok, "command": command,
                    "exit_code": result.returncode, "duration_seconds": round(time.monotonic() - started, 3), "timestamp": utc_now(),
                })
                if not ok: overall = "failed"
            except subprocess.TimeoutExpired as exc:
                evidence.append({"type": "test", "description": f"Verification timed out after {timeout}s", "source": "orchestrator", "verified": False, "command": command, "exit_code": None, "timestamp": utc_now()})
                overall = "failed"
            except OSError as exc:
                evidence.append({"type": "test", "description": f"Verification could not start: {type(exc).__name__}: {exc}", "source": "orchestrator", "verified": False, "command": command, "exit_code": None, "timestamp": utc_now()})
                overall = "failed"
        record = Verification(run_id, task["task_id"], execution["execution_id"], overall, evidence,
                              verifier="delegate-independent-local-verifier").to_dict()
        self.store.write_verification(run_id, task["task_id"], execution["execution_id"], record)
        return record
