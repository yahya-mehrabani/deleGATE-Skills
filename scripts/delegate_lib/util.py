"""Small shared helpers: errors, ids, time, locking, atomic JSON, redaction."""
from __future__ import annotations

import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import secrets
import tempfile
from pathlib import Path

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class DelegateError(Exception):
    """An expected failure. `code` is stable and machine readable."""

    def __init__(self, code: str, message: str, details=None, exit_code: int = 1):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details
        self.exit_code = exit_code


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"{prefix}-{stamp}-{secrets.token_hex(3)}"


def check_id(value: str, what: str) -> str:
    """Ids become file names, so anything that could traverse paths is rejected."""
    if not isinstance(value, str) or not ID_RE.match(value):
        raise DelegateError("invalid_id", f"Invalid {what} id {value!r}: use a-z, 0-9, '-' and '_'", exit_code=2)
    return value


def delegate_home() -> Path:
    return Path(os.environ.get("DELEGATE_HOME") or Path.home() / ".agents" / "delegate")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_hash(obj) -> str:
    return sha256_bytes(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode())


def atomic_write(path: Path, text: str) -> None:
    """Readers see either the old file or the new one, never a partial write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def write_json(path: Path, obj) -> None:
    atomic_write(path, json.dumps(obj, indent=2, sort_keys=False) + "\n")


def read_json(path: Path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise DelegateError("not_found", f"Missing file: {path}")
    except json.JSONDecodeError as exc:
        raise DelegateError("corrupt_state", f"Unreadable JSON in {path}: {exc}")


@contextlib.contextmanager
def file_lock(path: Path, blocking: bool = True):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            raise DelegateError("locked", f"Another process holds {path}")
        yield handle
    finally:
        handle.close()


SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)\b(authorization:\s*bearer\s+)[A-Za-z0-9._\-]{12,}"),
]
SENSITIVE_ENV_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|COOKIE)", re.I)


def secret_values() -> list:
    """Values of sensitive variables in our own environment, to scrub verbatim."""
    values = {v for k, v in os.environ.items() if SENSITIVE_ENV_RE.search(k) and len(v) >= 8 and not v.startswith("/")}
    return sorted(values, key=len, reverse=True)


def redact(text: str, extra=()) -> str:
    if not text:
        return text
    for value in extra:
        text = text.replace(value, "[REDACTED]")
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(lambda m: (m.group(1) if m.re.pattern.startswith("(?i)") else "") + "[REDACTED]", text)
    return text


def redact_obj(obj, extra=()):
    if isinstance(obj, str):
        return redact(obj, extra)
    if isinstance(obj, list):
        return [redact_obj(item, extra) for item in obj]
    if isinstance(obj, dict):
        return {key: redact_obj(value, extra) for key, value in obj.items()}
    return obj


def looks_secret(text: str) -> bool:
    return any(p.search(text) for p in SECRET_PATTERNS) or any(v in text for v in secret_values())


def truncate(text: str, limit: int) -> str:
    """Truncation is always announced, never silent."""
    if text is None or len(text) <= limit:
        return text
    return text[:limit] + f"\n[TRUNCATED by Delegate: {len(text) - limit} characters omitted; see artifacts]"
