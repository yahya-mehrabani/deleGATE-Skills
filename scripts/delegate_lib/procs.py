"""Linux process identity and termination. A PID alone is never an identity."""
from __future__ import annotations

import os
import signal
import time


def boot_id() -> str:
    try:
        with open("/proc/sys/kernel/random/boot_id") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _stat(pid: int):
    try:
        with open(f"/proc/{int(pid)}/stat") as handle:
            fields = handle.read().rsplit(")", 1)[1].split()
    except (OSError, ValueError, IndexError):
        return None
    return {"state": fields[0], "pgrp": int(fields[2]), "start_time": int(fields[19])}


def identity(pid: int) -> dict:
    info = _stat(pid)
    return {"pid": pid, "start_time": info["start_time"] if info else None, "boot_id": boot_id()}


def is_alive(ident: dict) -> bool:
    if not ident or not ident.get("pid") or ident.get("boot_id") != boot_id():
        return False
    info = _stat(ident["pid"])
    return bool(info and info["start_time"] == ident.get("start_time") and info["state"] not in ("Z", "X"))


def group_members(pgid: int) -> list:
    members = []
    for name in os.listdir("/proc"):
        if name.isdigit():
            info = _stat(int(name))
            if info and info["pgrp"] == pgid and info["state"] not in ("Z", "X"):
                members.append(int(name))
    return members


def terminate_group(pgid: int, grace: float, reap=None) -> bool:
    """SIGTERM, wait out the grace period, then SIGKILL. True only if nothing is left."""
    if not pgid or pgid <= 1 or pgid == os.getpgrp():
        return False
    for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 5)):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if reap:
                reap()
            if not group_members(pgid):
                return True
            time.sleep(0.05)
    return not group_members(pgid)
