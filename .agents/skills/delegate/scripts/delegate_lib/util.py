"""Small deterministic utilities shared across Delegate modules."""
from __future__ import annotations
import hashlib
import json
import os
import re
import secrets
import string
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id(prefix: str, length: int = 12) -> str:
    alphabet = string.ascii_lowercase + string.digits
    return f"{prefix}-{''.join(secrets.choice(alphabet) for _ in range(length))}"


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def hashlib_sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def safe_slug(value: str, fallback: str = "item") -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip(".-_")
    return (slug or fallback)[:64]


def is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
        return True
    except ValueError:
        return False


def parse_json_file(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _sanitize_persisted(value: Any) -> Any:
    """Redact common credential patterns from every JSON state/metadata write."""
    patterns = [
        (re.compile(r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|passwd|secret)\s*([:=])\s*([^\s,;]+)"), 1),
        (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), None),
        (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), None),
        (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), None),
        (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/-]{16,}"), None),
    ]
    if isinstance(value, str):
        for pattern, _ in patterns:
            if pattern.groups:
                value = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", value)
            else:
                value = pattern.sub("[REDACTED]", value)
        return value
    if isinstance(value, list):
        return [_sanitize_persisted(item) for item in value]
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if any(part in str(key).lower() for part in ("api_key", "token", "password", "secret", "credential", "private_key")):
                continue
            cleaned[key] = _sanitize_persisted(item)
        return cleaned
    return value


def write_json_file(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    value = _sanitize_persisted(value)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    payload = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    with temp.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)
    try:
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def bounded_text(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    suffix = f"\n[Delegate: truncated; original characters={len(text)}]"
    return text[:max(0, limit - len(suffix))] + suffix, True


def monotonic_seconds() -> float:
    return time.monotonic()
