"""Headless Runtime: direct CLI execution of agent adapters.

Supports process startup, background execution, process tracking, timeout and
cancellation handling, exit-code interpretation, and output collection. A
successful process start does not prove the agent accepted the task, and a
zero exit code does not independently prove task correctness — those
distinctions live in the parsed result and verification layers.
"""

import os
import shutil
import time

from .. import procman
from ..adapters import base as adapters
from ..errors import RuntimeErrorError
from . import base as rt


class HeadlessRuntime(rt.BaseRuntime):
    id = "headless"

    def __init__(self):
        self.id = "headless"
        # Popen handles for child processes started by THIS orchestrator
        # process; lets poll() reap true exit codes. Cross-process polls
        # (separate CLI invocations) cannot observe exit codes and rely on
        # parsed output instead (documented limitation).
        self._procs = {}

    def register(self):
        rt._REGISTRY["headless"] = self
        return self

    def capabilities(self):
        return {
            "background_execution": True,
            "cancellation": "supported",
            "status_inspection": "supported",
            "blocked_state_detection": "unsupported",
        }

    def is_available(self, config):
        if not shutil.which("python3"):
            return False, "python3 is not available; headless runtime requires it"
        return True, "headless runtime available"

    # -- start -------------------------------------------------------------

    def start(self, execution, task, prompt_file, config, store):
        adapter = adapters.get_adapter(execution["agent_id"])
        warnings, errors = adapter.validate_request(execution, config)
        if errors:
            raise RuntimeErrorError(
                "adapter rejected execution request: %s" % "; ".join(errors),
                details={"agent_id": execution["agent_id"], "errors": errors},
            )
        run_dir = store.run_dir(execution["run_id"])
        out_dir = os.path.join(run_dir, "executions", "io")
        stdout_path = os.path.join(out_dir, "%s.stdout" % execution["execution_id"])
        stderr_path = os.path.join(out_dir, "%s.stderr" % execution["execution_id"])
        argv = adapter.build_command(execution, prompt_file, config)
        cwd = execution.get("working_dir") or store.repo_root
        extra_env = adapter.extra_environment(execution)
        extra_env.setdefault("DELEGATE_RUN_ID", execution["run_id"])
        extra_env.setdefault("DELEGATE_EXECUTION_ID", execution["execution_id"])
        extra_env["DELEGATE_NESTING_DEPTH"] = str(_nesting_depth(execution))
        use_stdin = bool(adapter.capabilities().get("stdin_prompt")) and \
            (_argv_uses_stdin(argv) or hasattr(adapter, "prompt_stdin"))
        proc, identity = procman.spawn(
            argv, cwd=cwd, env_config=config,
            stdout_path=stdout_path, stderr_path=stderr_path,
            extra_env=extra_env,
            stdin_path=prompt_file if use_stdin else None,
        )
        self._procs[execution["execution_id"]] = proc
        rc = proc.poll()
        updates = {
            "status": "submitted",
            "argv": argv,
            "process": {
                "pid": proc.pid,
                "identity": identity,
                "stdout_path": os.path.relpath(stdout_path, run_dir),
                "stderr_path": os.path.relpath(stderr_path, run_dir),
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            "env_keys": sorted(extra_env.keys()),
            "start_time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "timeout_seconds": (config.get("execution") or {}).get("timeout_seconds", 1800),
            "warnings": execution.get("warnings", []) + warnings,
            "prompt_file": os.path.relpath(prompt_file, run_dir),
        }
        return updates

    def poll(self, execution, config, store):
        """Return (updates, normalized_status, result_payload)."""
        run_dir = store.run_dir(execution["run_id"])
        proc_meta = execution.get("process") or {}
        pid = proc_meta.get("pid")
        updates = {}
        started_at = execution.get("start_time")
        timeout = execution.get("timeout_seconds") \
            or (config.get("execution") or {}).get("timeout_seconds", 1800)
        elapsed = _elapsed_seconds(started_at)

        if proc_meta.get("finished"):
            # Already reaped by a previous poll but not yet finalized.
            return {}, "running", None

        exit_code = self._observed_exit_code(execution)
        if exit_code is not None:
            return self._reap(execution, config, store, exit_code)

        if elapsed is not None and elapsed > timeout:
            updates["timeout_exceeded"] = True
            return updates, "timed_out", None

        identity_now = procman.process_identity(pid)
        match = procman.identity_matches(proc_meta.get("identity"), identity_now)
        if identity_now is None:
            # Process no longer exists: reap output.
            exit_code = self._observed_exit_code(execution)
            return self._reap(execution, config, store, exit_code)
        if match is False:
            updates["warnings"] = list(execution.get("warnings", [])) + [
                "pid %s was reused by a different process; execution treated as lost" % pid]
            return updates, "failed", None
        return {}, "running", None

    def _observed_exit_code(self, execution):
        """True exit code when the child belongs to this process; else None."""
        proc = self._procs.get(execution["execution_id"])
        if proc is None:
            return (execution.get("process") or {}).get("exit_code")
        return proc.poll()

    def _reap(self, execution, config, store, exit_code=None):
        run_dir = store.run_dir(execution["run_id"])
        proc_meta = execution.get("process") or {}
        stdout_path = os.path.join(run_dir, proc_meta.get("stdout_path", "executions/io/x"))
        stderr_path = os.path.join(run_dir, proc_meta.get("stderr_path", "executions/io/x"))
        limits = config.get("limits") or {}
        output = procman.read_output(stdout_path, stderr_path,
                                     max_bytes=limits.get("max_output_bytes", 1048576))
        adapter = adapters.get_adapter(execution["agent_id"])
        if exit_code is None:
            exit_code = proc_meta.get("exit_code")
        parsed = adapter.parse_output(output["stdout"], output["stderr"],
                                      exit_code if exit_code is not None else 0, execution)
        updates = {
            "process": dict(proc_meta, finished=True, exit_code=exit_code),
            "exit_code": exit_code,
        }
        result_payload = {
            "parsed": parsed,
            "output": output,
        }
        return updates, parsed.get("status", "unknown"), result_payload

    def finish(self, execution, exit_code, config, store):
        """Collect output for a finished process and interpret it."""
        run_dir = store.run_dir(execution["run_id"])
        proc_meta = execution.get("process") or {}
        stdout_path = os.path.join(run_dir, proc_meta.get("stdout_path", "executions/io/x"))
        stderr_path = os.path.join(run_dir, proc_meta.get("stderr_path", "executions/io/x"))
        limits = config.get("limits") or {}
        output = procman.read_output(stdout_path, stderr_path,
                                     max_bytes=limits.get("max_output_bytes", 1048576))
        adapter = adapters.get_adapter(execution["agent_id"])
        parsed = adapter.parse_output(output["stdout"], output["stderr"], exit_code, execution)
        updates = {
            "process": dict(proc_meta, finished=True, exit_code=exit_code),
            "exit_code": exit_code,
        }
        return updates, parsed.get("status", "unknown"), {"parsed": parsed, "output": output}

    def cancel(self, execution, config):
        """Terminate the execution process with explicit outcome tracking."""
        proc_meta = execution.get("process") or {}
        pid = proc_meta.get("pid")
        grace = (config.get("execution") or {}).get("termination_grace_seconds", 10)
        if pid is None:
            return {"outcome": "unknown",
                    "reason": "no process recorded for execution %s" % execution["execution_id"]}
        identity_now = procman.process_identity(pid)
        match = procman.identity_matches(proc_meta.get("identity"), identity_now)
        if identity_now is None:
            return {"outcome": "terminated",
                    "reason": "process %s is no longer running" % pid}
        if match is False:
            return {"outcome": "unknown",
                    "reason": "pid %s belongs to a different process; refusing to signal" % pid}
        outcome = procman.terminate(pid, grace_seconds=grace)
        if outcome == "not_running":
            outcome = "terminated"
        return {"outcome": outcome, "reason": "SIGTERM->SIGKILL escalation applied (grace %ss)" % grace}


def _argv_uses_stdin(argv):
    return bool(argv) and argv[-1] == "-"


def _elapsed_seconds(iso_time):
    if not iso_time:
        return None
    import datetime
    try:
        t0 = datetime.datetime.strptime(iso_time, "%Y-%m-%dT%H:%M:%SZ")
        t0 = t0.replace(tzinfo=datetime.timezone.utc)
        return (datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds()
    except ValueError:
        return None


def _nesting_depth(execution):
    return int(execution.get("delegation_depth") or 0)


rt.build_registry()
HeadlessRuntime().register()
