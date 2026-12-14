"""Headless Runtime: direct subprocess execution of agent CLIs.

Responsibilities (spec §6.3): process startup, argument construction through
adapters, stdio handling, background execution, process tracking, timeout and
cancellation with graceful escalation, exit-code interpretation, output
collection, process recovery.

Design notes:
  - Children start in their own process group (start_new_session) so timeout
    and cancellation can terminate the whole tree, not just the parent CLI.
  - stdout/stderr stream to per-execution log files; nothing large is kept in
    memory or injected wholesale into the orchestration context.
  - A successful process start does NOT prove the agent accepted the task,
    and exit code 0 does NOT prove correctness — that separation is why
    results and verification are distinct contracts.
"""

import os
import signal
import subprocess
import time

from .. import redact as redact_lib
from . import RuntimeRegistry


class ProcessHandle:
    """In-memory handle for a live headless process (never persisted as-is)."""

    def __init__(self, popen, execution_id, log_paths, argv, cwd, env_keys):
        self.popen = popen
        self.execution_id = execution_id
        self.log_paths = log_paths
        self.argv = argv
        self.cwd = cwd
        self.env_keys = sorted(env_keys)
        self.started_monotonic = time.monotonic()
        self.start_time_probe = _proc_start_time(popen.pid)


def _proc_start_time(pid):
    """Boot-relative start time (jiffies) for PID-reuse-proof identity (Linux)."""
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as handle:
            fields = handle.read().rsplit(") ", 1)[1].split()
        return int(fields[19])
    except (OSError, IndexError, ValueError):
        return None


def process_is_alive(pid, expected_start=None, cmdline_hint=None, cwd_hint=None):
    """Validate a recorded process identity (spec §5.6: PIDs are not durable identities)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False, "process not found"
    except PermissionError:
        pass  # exists but owned by another user
    except OSError:
        return False, "process not found"
    actual_start = _proc_start_time(pid)
    if expected_start is not None and actual_start is not None:
        if actual_start != expected_start:
            return False, "pid reuse detected (start time mismatch)"
    if cmdline_hint:
        cmdline = _proc_cmdline(pid)
        if cmdline is not None and cmdline_hint not in cmdline:
            return False, "cmdline mismatch (pid reuse suspected)"
    if cwd_hint:
        try:
            actual_cwd = os.path.realpath(f"/proc/{pid}/cwd")
            if actual_cwd != os.path.realpath(cwd_hint):
                return False, "cwd mismatch (pid reuse suspected)"
        except OSError:
            pass
    return True, "identity validated"


def _proc_cmdline(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            return handle.read().decode("utf-8", errors="replace").replace("\x00", " ")
    except OSError:
        return None


def _is_dead(pid):
    """Zombie-aware liveness check.

    Deliberately does NOT waitpid (that would steal the exit status from the
    engine's Popen.poll()); a zombie in /proc counts as dead. On systems
    without /proc, falls back to kill(pid, 0), which cannot distinguish a
    zombie — documented degradation on e.g. macOS.
    """
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as handle:
            state = handle.read().rsplit(") ", 1)[1].split()[0]
        return state == "Z"
    except (OSError, IndexError, ValueError):
        pass
    try:
        os.kill(pid, 0)
        return False
    except (ProcessLookupError, OSError):
        return True


def terminate_tree(pid, grace_seconds=10.0):
    """SIGTERM the process group, wait a grace period, then SIGKILL. Returns outcome."""
    outcome = {"termination_initiated": True, "terminated": None, "escalated": False}
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, OSError):
            outcome["terminated"] = False
            outcome["outcome"] = "unknown"
            return outcome
    deadline = time.monotonic() + max(grace_seconds, 0.5)
    while time.monotonic() < deadline:
        if _is_dead(pid):
            outcome["terminated"] = True
            outcome["outcome"] = "terminated"
            return outcome
        time.sleep(0.05)
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
        outcome["escalated"] = True
    except (ProcessLookupError, OSError):
        try:
            os.kill(pid, signal.SIGKILL)
            outcome["escalated"] = True
        except (ProcessLookupError, OSError):
            pass
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if _is_dead(pid):
            outcome["terminated"] = True
            outcome["outcome"] = "terminated"
            return outcome
        time.sleep(0.05)
    outcome["terminated"] = False
    outcome["outcome"] = "unknown"
    return outcome


@RuntimeRegistry.register
class HeadlessRuntime:
    id = "headless"
    display_name = "Headless (direct CLI subprocess)"

    def report_capabilities(self):
        return {
            "id": self.id,
            "display_name": self.display_name,
            "available": True,
            "background_execution": True,
            "cancellation": "supported",
            "timeout": "supported",
            "notes": [
                "process start does not prove the agent accepted the task",
                "exit code 0 does not prove task correctness",
            ],
        }

    def available(self, config):
        return True

    def compatible_with(self, agent_capability):
        headless = agent_capability.get("execution", {}).get("headless")
        return headless is True

    # ------------------------------------------------------------ execution
    def start(self, adapter, prompt, model, effort, cwd, env_policy, extra_env=None,
              log_dir=None, extra_args=None, extra_allow_env=None):
        """Launch the agent. Returns (handle, process_metadata, prompt_file)."""
        argv, prompt_mode = adapter.build_command(prompt, model=model, effort=effort, extra_args=extra_args)
        if prompt_mode != "argv":
            raise RuntimeError(f"unsupported prompt mode {prompt_mode!r} for headless runtime")
        os.makedirs(cwd, exist_ok=True)
        os.makedirs(log_dir, exist_ok=True)
        env = redact_lib.build_child_env(env_policy, extra_allow=extra_allow_env, extra=extra_env)
        stdout_path = os.path.join(log_dir, "stdout.log")
        stderr_path = os.path.join(log_dir, "stderr.log")
        stdout_file = open(stdout_path, "wb")
        stderr_file = open(stderr_path, "wb")
        try:
            popen = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                stdout=stdout_file,
                stderr=stderr_file,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        finally:
            stdout_file.close()
            stderr_file.close()
        metadata = {
            "pid": popen.pid,
            "cmdline_redacted": redact_lib.redact_text(" ".join(argv[:6])) + (" ... <prompt omitted>" if len(argv) > 7 else ""),
            "cwd": os.path.abspath(cwd),
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "start_time_probe": _proc_start_time(popen.pid),
            "env_keys": sorted(env.keys()),
        }
        handle = ProcessHandle(
            popen=popen,
            execution_id=None,
            log_paths={"stdout": stdout_path, "stderr": stderr_path},
            argv=argv,
            cwd=os.path.abspath(cwd),
            env_keys=sorted(env.keys()),
        )
        return handle, metadata

    def poll(self, handle):
        return handle.popen.poll()

    def read_logs(self, handle):
        out = _read_file_tail(handle.log_paths["stdout"])
        err = _read_file_tail(handle.log_paths["stderr"])
        return out, err

    def cancel(self, handle, grace_seconds=10.0):
        return terminate_tree(handle.popen.pid, grace_seconds)

    def collect(self, handle):
        """Collect logs after exit; returns (stdout_text, stderr_text)."""
        out = _read_file(handle.log_paths["stdout"])
        err = _read_file(handle.log_paths["stderr"])
        return out, err


def _read_file(path, max_bytes=2_000_000):
    try:
        with open(path, "rb") as handle:
            data = handle.read(max_bytes + 1)
        if len(data) > max_bytes:
            return data[:max_bytes].decode("utf-8", errors="replace") + "\n... [truncated]"
        return data.decode("utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def _read_file_tail(path, tail_bytes=100_000):
    data = _read_file(path)
    if len(data) > tail_bytes:
        return data[-tail_bytes:]
    return data
