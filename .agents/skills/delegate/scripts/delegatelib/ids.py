"""Stable, unique identifier generation.

Process IDs are never used as durable identities (OSes reuse PIDs); every run,
task, execution, event, artifact and approval gets a first-class identifier of
the form <prefix>-<base36-time><base36-random>.
"""

import secrets
import time

_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _b36(n: int) -> str:
    if n == 0:
        return "0"
    out = []
    while n:
        n, r = divmod(n, 36)
        out.append(_B36[r])
    return "".join(reversed(out))


def new_id(prefix: str) -> str:
    ts = _b36(int(time.time() * 1000))
    rnd = "".join(secrets.choice(_B36) for _ in range(8))
    return f"{prefix}-{ts}{rnd}"


def new_run_id() -> str:
    return new_id("run")


def new_task_id() -> str:
    return new_id("task")


def new_execution_id() -> str:
    return new_id("exec")


def new_event_id() -> str:
    return new_id("evt")


def new_artifact_id() -> str:
    return new_id("art")


def new_approval_id() -> str:
    return new_id("apr")
