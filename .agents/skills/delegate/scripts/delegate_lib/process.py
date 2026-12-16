"""Bounded, cancellable local process supervision for Headless executions."""
from __future__ import annotations
import hashlib
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from .errors import AdapterError, StateError
from .security import redact_text
from .util import utc_now, write_json_file


def _read_pid_identity(pid: int) -> str | None:
    """Linux process start tick identity; None means the platform cannot verify it."""
    stat_path = Path(f"/proc/{pid}/stat")
    try:
        raw = stat_path.read_text(encoding="utf-8")
        # comm can contain spaces and ')' so split after the final ')' delimiter.
        fields = raw[raw.rfind(")") + 2:].split()
        return fields[19]  # field 22 (starttime); field list starts at field 3.
    except (OSError, IndexError):
        return None


def inspect_process(record: dict[str, Any]) -> dict[str, Any]:
    pid = record.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return {"status": "unknown", "identity_verified": False}
    try:
        os.kill(pid, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    except PermissionError:
        alive = True
    if not alive:
        return {"status": "not_running", "identity_verified": True}
    expected = record.get("process_identity")
    current = _read_pid_identity(pid)
    if expected and current:
        return {"status": "running" if current == expected else "pid_reused", "identity_verified": current == expected}
    return {"status": "unknown", "identity_verified": False, "reason": "Process identity cannot be verified on this platform"}


class _BoundedReader(threading.Thread):
    def __init__(self, stream, limit: int):
        super().__init__(daemon=True)
        self.stream, self.limit = stream, limit
        self.data = bytearray()
        self.truncated = False
        self.error: str | None = None

    def run(self):
        try:
            while True:
                chunk = self.stream.read(65536)
                if not chunk:
                    break
                remaining = self.limit - len(self.data)
                if remaining > 0:
                    self.data.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    self.truncated = True
        except (OSError, ValueError) as exc:
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            try: self.stream.close()
            except OSError: pass


class ProcessManager:
    def __init__(self, config: dict[str, Any], store):
        self.config = config
        self.store = store
        self.exec_cfg = config.get("execution", {})
        self.output_limit = int(self.exec_cfg.get("max_output_bytes", 1_048_576))
        self.grace = float(self.exec_cfg.get("termination_grace_seconds", 5))

    def _terminate(self, process: subprocess.Popen, process_group: int | None, force: bool = False) -> bool:
        try:
            if os.name == "nt":
                process.kill() if force else process.terminate()
            elif process_group:
                os.killpg(process_group, signal.SIGKILL if force else signal.SIGTERM)
            else:
                process.kill() if force else process.terminate()
            return True
        except (ProcessLookupError, PermissionError, OSError):
            return False

    def run(self, run_id: str, execution: dict[str, Any], invocation, adapter, task: dict[str, Any]) -> dict[str, Any]:
        execution_id = execution["execution_id"]
        current = self.store.get_execution(run_id, execution_id)
        if current.get("status") == "cancelled" or self.store.cancel_requested(run_id, execution_id):
            if current.get("status") in {"created", "starting"}:
                self.store.update_execution(run_id, execution_id, {
                    "cancellation": {"status": "terminated", "terminated_at": utc_now(), "note": "Cancelled before process startup"},
                    "process_state": "not_started",
                }, status="cancelled")
            return {"status": "cancelled", "exit_code": None, "stdout": "", "stderr": "",
                    "summary": "Execution cancelled before process startup", "error": None,
                    "cancellation": {"status": "terminated"}}
        cwd = invocation.cwd.resolve()
        if not cwd.is_dir():
            raise AdapterError(f"Execution working directory does not exist: {cwd}")
        argv = invocation.argv
        if not argv or not Path(argv[0]).is_absolute() and not shutil_which(argv[0]):
            raise AdapterError(f"Executable is not available: {argv[0] if argv else '<empty>'}")
        self.store.update_execution(run_id, execution_id, {"started_at": utc_now(), "working_directory": str(cwd),
            "adapter_version": adapter.adapter_version, "cli_version": getattr(adapter, "cli_version", None),
            "requested_model": invocation.requested_model, "effective_model": invocation.effective_model,
            "requested_effort": invocation.requested_effort, "effective_effort": invocation.effective_effort,
            "selection_reason": invocation.selection_reason}, status="starting")
        # Recheck after the transition: cancellation may race with worker startup.
        if self.store.cancel_requested(run_id, execution_id):
            self.store.update_execution(run_id, execution_id, {
                "cancellation": {"status": "terminated", "terminated_at": utc_now(), "note": "Cancelled before process creation"},
                "process_state": "not_started",
            }, status="cancelled")
            return {"status": "cancelled", "exit_code": None, "stdout": "", "stderr": "",
                    "summary": "Execution cancelled before process creation", "error": None,
                    "cancellation": {"status": "terminated"}}
        process_dir = self.store.run_dir(run_id) / "executions" / execution_id
        process_dir.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        start_wall = utc_now()
        try:
            process = subprocess.Popen(
                argv, cwd=str(cwd), env=invocation.environment, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False,
                close_fds=True, start_new_session=(os.name != "nt"),
            )
        except FileNotFoundError as exc:
            self.store.update_execution(run_id, execution_id, {"failure_classification": "startup_failure", "error": str(exc)}, status="failed")
            return {"status": "failed", "exit_code": None, "stdout": "", "stderr": str(exc), "error": {"classification": "startup_failure", "message": str(exc)}}
        except OSError as exc:
            self.store.update_execution(run_id, execution_id, {"failure_classification": "startup_failure", "error": str(exc)}, status="failed")
            return {"status": "failed", "exit_code": None, "stdout": "", "stderr": str(exc), "error": {"classification": "startup_failure", "message": str(exc)}}

        identity = _read_pid_identity(process.pid)
        process_record = {
            "execution_id": execution_id, "pid": process.pid,
            "process_group": process.pid if os.name != "nt" else None,
            "process_identity": identity, "identity_verified": identity is not None,
            "started_at": start_wall, "working_directory": str(cwd),
            "executable": Path(argv[0]).name,
            "argv_sha256": hashlib.sha256("\0".join(argv).encode("utf-8", "replace")).hexdigest(),
            "runtime": "headless", "adapter_version": adapter.adapter_version,
        }
        self.store.write_process(run_id, execution_id, process_record)
        self.store.update_execution(run_id, execution_id, {"process": {k: v for k, v in process_record.items() if k != "argv_sha256"}}, status="submitted")

        stdout_reader = _BoundedReader(process.stdout, self.output_limit)
        stderr_reader = _BoundedReader(process.stderr, self.output_limit)
        stdout_reader.start(); stderr_reader.start()
        write_error = None
        # If cancellation arrived during process creation, do not submit any input.
        # A request racing with the actual write remains conservatively observable
        # through the submission status and subsequent process reconciliation.
        cancel_requested = self.store.cancel_requested(run_id, execution_id)
        try:
            if invocation.prompt and not cancel_requested:
                process.stdin.write(invocation.prompt.encode("utf-8"))
                process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            write_error = f"Prompt submission failed: {type(exc).__name__}: {exc}"
        finally:
            try: process.stdin.close()
            except (OSError, AttributeError): pass
        # Do not label a prompt as submitted when stdin rejected the write.
        # The provider may nevertheless have observed some/all bytes, so this
        # is ambiguous and must be reconciled rather than retried automatically.
        self.store.update_execution(run_id, execution_id, {
            "input_submission_status": "unknown" if write_error else ("not_submitted" if cancel_requested else "submitted"),
            "input_submitted_at": utc_now() if not write_error and not cancel_requested else None,
            "prompt_submission_error": write_error,
        }, status="running")

        timed_out = False
        termination_initiated = False
        while process.poll() is None:
            if self.store.cancel_requested(run_id, execution_id):
                cancel_requested = True
                cancellation = {"status": "accepted", "requested_at": start_wall, "accepted_at": utc_now()}
                self.store.update_execution(run_id, execution_id, {"cancellation": cancellation})
                termination_initiated = self._terminate(process, process_record["process_group"])
                cancellation["status"] = "termination_initiated" if termination_initiated else "outcome_unknown"
                cancellation["termination_initiated_at"] = utc_now()
                self.store.update_execution(run_id, execution_id, {"cancellation": cancellation})
                try: process.wait(timeout=self.grace)
                except subprocess.TimeoutExpired:
                    self._terminate(process, process_record["process_group"], force=True)
                    try: process.wait(timeout=max(1, self.grace))
                    except subprocess.TimeoutExpired: pass
                break
            if invocation.timeout_seconds > 0 and time.monotonic() - started > invocation.timeout_seconds:
                timed_out = True
                self.store.append_event(run_id, "execution.timeout", {"timeout_seconds": invocation.timeout_seconds}, execution_id=execution_id)
                self._terminate(process, process_record["process_group"])
                try: process.wait(timeout=self.grace)
                except subprocess.TimeoutExpired:
                    self._terminate(process, process_record["process_group"], force=True)
                    try: process.wait(timeout=max(1, self.grace))
                    except subprocess.TimeoutExpired: pass
                break
            time.sleep(0.1)
        try: process.wait(timeout=1)
        except subprocess.TimeoutExpired: pass
        stdout_reader.join(timeout=3); stderr_reader.join(timeout=3)
        stdout = bytes(stdout_reader.data).decode("utf-8", "replace")
        stderr = bytes(stderr_reader.data).decode("utf-8", "replace")
        stdout = redact_text(stdout, self.config)
        stderr = redact_text(stderr, self.config)
        out_truncated = stdout_reader.truncated
        err_truncated = stderr_reader.truncated
        if out_truncated: stdout += "\n[Delegate: stdout truncated at configured output limit]"
        if err_truncated: stderr += "\n[Delegate: stderr truncated at configured output limit]"
        if write_error: stderr = (stderr + "\n" + redact_text(write_error, self.config)).strip()
        if self.config.get("context", {}).get("retain_transcripts", True):
            (process_dir / "stdout.txt").write_text(stdout, encoding="utf-8")
            (process_dir / "stderr.txt").write_text(stderr, encoding="utf-8")
        exit_code = process.poll()
        duration = round(time.monotonic() - started, 3)
        observed = utc_now()
        self.store.update_execution(run_id, execution_id, {"ended_at": observed, "duration_seconds": duration,
            "exit_code": exit_code, "output_truncated": {"stdout": out_truncated, "stderr": err_truncated},
            "process_state": "terminated" if exit_code is not None else "unknown"})

        if timed_out:
            if exit_code is None:
                status, error = "unknown", {"classification": "unknown", "message": "Timeout occurred but process termination could not be confirmed"}
                self.store.update_execution(run_id, execution_id, {"failure_classification": "timeout", "cancellation": {"status": "outcome_unknown", "terminated_at": None}}, status="unknown")
            else:
                status, error = "timed_out", {"classification": "timeout", "timeout_seconds": invocation.timeout_seconds}
                self.store.update_execution(run_id, execution_id, {"failure_classification": "timeout", "cancellation": {"status": "terminated", "terminated_at": observed}}, status="timed_out")
        elif cancel_requested:
            cancelled = exit_code is not None
            cancellation = {"status": "terminated" if cancelled else "outcome_unknown", "terminated_at": observed if cancelled else None}
            self.store.update_execution(run_id, execution_id, {"cancellation": cancellation}, status="cancelled" if cancelled else "unknown")
            status, error = ("cancelled", None) if cancelled else ("unknown", {"classification": "unknown", "message": "Cancellation outcome could not be established"})
        elif write_error:
            status, error = "unknown", {"classification": "unknown", "message": write_error}
            self.store.update_execution(run_id, execution_id, {
                "failure_classification": "ambiguous_submission",
                "process_state": "terminated" if exit_code is not None else "unknown",
            }, status="unknown")
        else:
            parsed = adapter.parse_output(stdout, stderr, int(exit_code if exit_code is not None else 255), self.config)
            status, error = parsed.status, parsed.error
            parsed_summary = parsed.summary
            parsed_structured = parsed.structured
            parsed_warnings = parsed.warnings or []
            if status == "completed":
                self.store.update_execution(run_id, execution_id, {"process_state": "terminated"}, status="completed")
            elif status == "blocked":
                self.store.update_execution(run_id, execution_id, {"failure_classification": error.get("classification") if error else "permission_denied"}, status="blocked")
            elif status == "invalid":
                self.store.update_execution(run_id, execution_id, {"failure_classification": "result_validation_failure"}, status="failed")
                status = "failed"
            else:
                self.store.update_execution(run_id, execution_id, {"failure_classification": error.get("classification") if error else "process_crash"}, status="failed")
        return {"status": status, "exit_code": exit_code, "stdout": stdout, "stderr": stderr,
                "summary": locals().get("parsed_summary", stdout.strip() or stderr.strip() or f"Execution {status}"),
                "structured": locals().get("parsed_structured"), "warnings": locals().get("parsed_warnings", []),
                "error": error, "duration_seconds": duration, "process_record": process_record,
                "output_truncated": {"stdout": out_truncated, "stderr": err_truncated},
                "cancellation": {"status": "terminated" if cancel_requested and exit_code is not None else ("outcome_unknown" if cancel_requested else "not_requested")}}


def shutil_which(executable: str) -> str | None:
    import shutil
    return shutil.which(executable)
