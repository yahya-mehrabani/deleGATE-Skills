"""Durable-write primitives: atomic file writes, JSONL append, and the
per-run advisory lock (split from state.py per the consolidation target
layout; see docs/consolidation-assessment.md section 4).

All writes are atomic (temp file + rename + fsync). The lock is POSIX flock
with a bounded wait: contention beyond the timeout raises ConflictError
instead of blocking forever. Windows/msvcrt support is deliberately not
claimed — the platform matrix in docs/host-compatibility.md states what is
verified (POSIX) and what is unknown.
"""

import errno
import fcntl
import json
import os
import time

from . import ids as IDS
from .errors import ConflictError


def now_iso():
    """UTC timestamp in the canonical delegate format."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def atomic_write(path, data, binary=False):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    tmp = "%s.tmp.%s" % (path, IDS._hex(6))
    mode = "wb" if binary else "w"
    with open(tmp, mode, encoding=None if binary else "utf-8") as fh:
        if binary:
            fh.write(data)
        else:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    os.replace(tmp, path)


def atomic_write_json(path, obj):
    atomic_write(path, json.dumps(obj, indent=2, sort_keys=False) + "\n")


def append_jsonl(path, obj):
    """Append one JSON record as a line, flushed and fsynced (append-only)."""
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    line = json.dumps(obj, separators=(",", ":")) + "\n"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


class RunLock(object):
    """Advisory exclusive lock over a run directory (POSIX flock).

    Usage:
        with RunLock(run_dir):
            ... read, mutate, atomically write ...

    A bounded acquisition loop keeps a stuck holder from blocking the
    orchestrator forever; on timeout the lock raises ConflictError with the
    lock path for diagnostics.
    """

    def __init__(self, run_dir, timeout=30):
        self.path = os.path.join(run_dir, ".lock")
        self.timeout = timeout
        self._fh = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._fh = open(self.path, "w")
        deadline = time.time() + self.timeout
        while True:
            try:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.time() > deadline:
                    self._fh.close()
                    raise ConflictError(
                        "timed out acquiring run lock: %s" % self.path,
                        details={"path": self.path},
                    )
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None
