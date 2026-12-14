"""Cross-process file locking.

Prefer fcntl.flock (Linux/macOS). Where fcntl is unavailable (e.g. Windows),
fall back to O_CREAT|O_EXCL lock files with stale-lock recovery so a crashed
orchestrator cannot permanently wedge a run.
"""

import errno
import os
import time


class LockTimeout(Exception):
    pass


class FileLock:
    def __init__(self, path, timeout=15.0, stale_seconds=120):
        self.path = str(path) + ".lock"
        self.timeout = timeout
        self.stale_seconds = stale_seconds
        self._fd = None
        self._locked = False

    def acquire(self):
        deadline = time.time() + self.timeout
        os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
        while True:
            try:
                import fcntl  # noqa: F401

                self._fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
                try:
                    fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    os.write(self._fd, str(os.getpid()).encode())
                    self._locked = True
                    return self
                except OSError:
                    os.close(self._fd)
                    self._fd = None
            except ImportError:
                try:
                    fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o644)
                    os.write(fd, f"{os.getpid()} {time.time()}".encode())
                    self._fd = fd
                    self._locked = True
                    return self
                except OSError as exc:
                    if exc.errno != errno.EEXIST:
                        raise
                    self._recover_stale()
            if time.time() >= deadline:
                raise LockTimeout(f"could not acquire lock {self.path} within {self.timeout}s")
            time.sleep(0.05)

    def _recover_stale(self):
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read().split()
            if len(content) >= 2:
                created = float(content[1])
                if time.time() - created > self.stale_seconds:
                    os.unlink(self.path)
        except (OSError, ValueError):
            pass

    def release(self):
        if not self._locked:
            return
        try:
            try:
                import fcntl

                fcntl.flock(self._fd, fcntl.LOCK_UN)
            except ImportError:
                pass
        finally:
            if self._fd is not None:
                try:
                    os.close(self._fd)
                finally:
                    try:
                        os.unlink(self.path)
                    except OSError:
                        pass
            self._fd = None
            self._locked = False

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
        return False
