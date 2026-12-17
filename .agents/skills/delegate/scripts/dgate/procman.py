"""Process lifecycle management for headless execution.

Responsibilities (spec 5.5, 16.1, 16.2):
- Spawn child processes with an allowlisted environment.
- Capture stdout/stderr to files under the run directory.
- Record durable process identity (PID + start time + command line) so that
  PID reuse can be detected.
- Enforce timeouts with a grace period and escalation (SIGTERM -> SIGKILL).
- Cancellation with explicit outcome tracking; never claim success merely
  because a signal was sent.
"""

import os
import signal
import subprocess
import time

from .errors import RuntimeErrorError
from .security import build_environment


def _process_state(pid):
    """Return the process state character from /proc, or None."""
    try:
        with open("/proc/%d/stat" % pid, "r") as fh:
            stat = fh.read()
        rest = stat[stat.rindex(")") + 2:].split()
        return rest[0]
    except (OSError, ValueError, IndexError):
        return None


def _read_pid_start(pid):
    """Return (start_time_seconds, cmdline) for a PID on Linux, else (None, None)."""
    stat_path = "/proc/%d/stat" % pid
    try:
        with open(stat_path, "r") as fh:
            stat = fh.read()
        # The comm field may contain spaces; parse after the closing paren.
        rest = stat[stat.rindex(")") + 2:].split()
        starttime_ticks = rest[19]
        with open("/proc/%d/cmdline" % pid, "rb") as cfh:
            cmdline = cfh.read().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
        boot = _boot_time()
        return float(starttime_ticks) / os.sysconf("SC_CLK_TCK") + boot, cmdline
    except (OSError, ValueError, IndexError):
        return None, None


def _boot_time():
    try:
        with open("/proc/stat") as fh:
            for line in fh:
                if line.startswith("btime"):
                    return float(line.split()[1])
    except OSError:
        pass
    return 0.0


def process_identity(pid):
    """Durable identity snapshot for a running process, or None.

    Zombie processes are treated as dead: they have exited and will never
    produce more output, but os.kill(pid, 0) still succeeds for them.
    """
    if pid is None:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    if _process_state(pid) == "Z":
        return None
    start, cmdline = _read_pid_start(pid)
    return {"pid": pid, "start_time": start, "cmdline": cmdline}


def identity_matches(recorded, current):
    """True when a live process still looks like the recorded execution process.

    PID reuse is detected by comparing start time and command line.
    Missing evidence (non-Linux hosts) yields a conservative None.
    """
    if not recorded or not current:
        return None
    if recorded.get("start_time") is None or current.get("start_time") is None:
        return None
    if recorded.get("cmdline") and current.get("cmdline") \
            and recorded["cmdline"] != current["cmdline"]:
        return False
    return abs((recorded["start_time"] or 0) - (current["start_time"] or 0)) < 0.01


def spawn(argv, *, cwd, env_config, stdout_path, stderr_path, extra_env=None,
          stdin_path=None):
    """Start a child process with an allowlisted environment.

    Returns (popen, identity). Raises RuntimeErrorError on spawn failure.
    """
    env = build_environment(env_config, extra=extra_env)
    env.setdefault("LC_ALL", "C.UTF-8")
    for key in ("PATH",):
        if key not in env or not env[key]:
            raise RuntimeErrorError("PATH is missing from the allowlisted environment")
    os.makedirs(os.path.dirname(stdout_path), exist_ok=True)
    os.makedirs(os.path.dirname(stderr_path), exist_ok=True)
    stdin_fh = open(stdin_path, "rb") if stdin_path else subprocess.DEVNULL
    try:
        with open(stdout_path, "wb") as out, open(stderr_path, "wb") as err:
            proc = subprocess.Popen(
                argv, cwd=cwd, env=env, stdin=stdin_fh, stdout=out, stderr=err,
                start_new_session=True,
            )
    except FileNotFoundError as exc:
        raise RuntimeErrorError(
            "failed to start %r: executable not found (%s)" % (argv[0] if argv else "?", exc),
            details={"argv": argv},
        )
    except OSError as exc:
        raise RuntimeErrorError("failed to start %r: %s" % (argv[0] if argv else "?", exc),
                                details={"argv": argv})
    finally:
        if stdin_path:
            stdin_fh.close()
    return proc, process_identity(proc.pid)


def is_alive(pid):
    if pid is None:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return _process_state(pid) != "Z"


def terminate(pid, grace_seconds=10):
    """Escalating termination. Returns one of:
    'terminated', 'termination_initiated', 'not_running', 'unknown'.
    """
    if not is_alive(pid):
        return "not_running"
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return "not_running"
    except OSError:
        return "unknown"
    deadline = time.time() + max(grace_seconds, 0)
    while time.time() < deadline:
        if not is_alive(pid):
            return "terminated"
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return "terminated"
    except OSError:
        return "unknown"
    deadline = time.time() + 5
    while time.time() < deadline:
        if not is_alive(pid):
            return "terminated"
        time.sleep(0.1)
    return "unknown"


def read_output(stdout_path, stderr_path, max_bytes=1048576):
    """Read captured output, truncated explicitly from the middle when too large."""
    def _read2(path):
        try:
            size = os.path.getsize(path)
            with open(path, "rb") as fh:
                if size <= max_bytes:
                    return fh.read().decode("utf-8", "replace"), size, False
                head = fh.read(max_bytes // 2).decode("utf-8", "replace")
                fh.seek(size - max_bytes // 4)
                tail = fh.read(max_bytes // 4).decode("utf-8", "replace")
                marker = "\n...[%d bytes truncated]...\n" % (size - max_bytes // 2 - max_bytes // 4)
                return head + marker + tail, size, True
        except OSError:
            return "", 0, False

    out, out_size, out_trunc = _read2(stdout_path)
    err, err_size, err_trunc = _read2(stderr_path)
    return {
        "stdout": out, "stderr": err,
        "stdout_bytes": out_size, "stderr_bytes": err_size,
        "stdout_truncated": out_trunc, "stderr_truncated": err_trunc,
    }
