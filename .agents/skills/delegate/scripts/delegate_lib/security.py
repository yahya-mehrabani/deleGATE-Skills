"""Trust-boundary helpers, environment minimization, redaction, and path safety."""
from __future__ import annotations
import os
import re
from pathlib import Path
from typing import Any
from .errors import AuthorizationError, SecurityError
from .util import is_within

DEFAULT_SECRET_PATTERNS = [
    r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|passwd|secret)\s*([:=])\s*([^\s,;]+)",
    r"\bsk-[A-Za-z0-9_-]{16,}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"(?i)bearer\s+[A-Za-z0-9._~+/-]{16,}",
]


def build_environment(config: dict[str, Any], extra: dict[str, str] | None = None) -> dict[str, str]:
    security = config.get("security", {})
    allowed = set(security.get("environment_allowlist", []))
    source = os.environ if extra is None else extra
    env = {key: value for key, value in source.items() if key in allowed and isinstance(value, str)}
    # Never inherit shell injection or credential variables merely because they are present.
    return env


def redact_text(value: str, config: dict[str, Any] | None = None) -> str:
    patterns = list(DEFAULT_SECRET_PATTERNS)
    if config:
        patterns.extend(config.get("security", {}).get("redact_patterns", []) or [])
    for raw_pattern in patterns:
        try:
            value = re.sub(raw_pattern, lambda match: _redaction(match), value)
        except re.error:
            # Invalid user regex is ignored but remains a configuration warning elsewhere.
            continue
    return value


def _redaction(match: re.Match[str]) -> str:
    if match.lastindex and match.lastindex >= 3:
        return f"{match.group(1)}{match.group(2)}[REDACTED]"
    return "[REDACTED]"


def safe_artifact_path(path_text: str, allowed_root: Path, must_exist: bool = False) -> Path:
    if not path_text or "\x00" in path_text:
        raise SecurityError("Artifact path is empty or invalid")
    candidate = Path(path_text)
    if candidate.is_absolute():
        resolved = candidate.resolve(strict=must_exist)
    else:
        resolved = (allowed_root / candidate).resolve(strict=must_exist)
    if not is_within(resolved, allowed_root):
        raise SecurityError(f"Artifact path escapes its permitted root: {path_text}")
    return resolved


def require_trusted_repository(trusted: bool, action: str) -> None:
    if not trusted:
        raise AuthorizationError(f"Repository-level {action} is untrusted. Re-run with explicit repository trust after reviewing its contents.")


def require_operation_approval(store, run_id: str, operation: str, required: bool = True) -> None:
    if required and not store.has_approval(run_id, operation):
        raise AuthorizationError(f"Explicit approval is required for operation {operation!r}; approve this exact operation for this Run")


def classify_untrusted(value: str, source: str) -> dict[str, str]:
    return {"content": value, "trust": "untrusted", "source": source}
