"""Identifier generation and validation.

Identifiers are stable, unique, and safe to use as file name components:
  run-id        run-<yyyyymmddThhmmssZ>-<8 hex>
  task-id       task-<4 hex>            (unique within a run)
  execution-id  exec-<12 hex>           (every attempt gets a new one)
  artifact-id   art-<12 hex>
  event-id      evt-<16 hex>
  approval-id   apr-<8 hex>
"""

import datetime
import re
import secrets

_HEX = "0123456789abcdef"
_ID_RE = re.compile(r"^(run|task|exec|art|evt|apr)-[0-9a-zA-Z\-]+$")


def _hex(n):
    return "".join(secrets.choice(_HEX) for _ in range(n))


def _stamp():
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y%m%dT%H%M%SZ")


def new_run_id():
    return "run-%s-%s" % (_stamp(), _hex(8))


def new_task_id():
    return "task-%s" % _hex(4)


def new_execution_id():
    return "exec-%s" % _hex(12)


def new_artifact_id():
    return "art-%s" % _hex(12)


def new_event_id():
    return "evt-%s" % _hex(16)


def new_approval_id():
    return "apr-%s" % _hex(8)


def new_branch_name(run_id, task_id, execution_id=None):
    if execution_id:
        return "delegate/%s/%s/%s" % (run_id, task_id, execution_id)
    return "delegate/%s/%s" % (run_id, task_id)


def is_safe_id(value):
    """True if value is a delegate identifier safe for use as a path component."""
    if not isinstance(value, str) or not value or len(value) > 128:
        return False
    if value.startswith("."):
        return False
    if not _ID_RE.match(value):
        return False
    if ".." in value or "/" in value or "\\" in value:
        return False
    return True
