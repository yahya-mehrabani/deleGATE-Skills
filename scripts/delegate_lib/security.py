"""Security controls: secret redaction, allowlisted environments, trust boundaries, recursion guards."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .common import Refused, safe_inside

DEFAULT_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TERM",
    "TMPDIR",
    "USER",
    "LOGNAME",
    "SHELL",
    "TZ",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
)

SECRET_PATTERNS = (
    re.compile(r"(?i)\b(api[_-]?key|secret|token|password|passwd|authorization|bearer)\b(\s*[:=]\s*|\s+)(bearer\s+)?[^\s'\"\\]{6,}"),
    re.compile(r"\b(sk|pk|ghp|gho|ghs|ghu|xox[abp]|AIza|ant-[a-z0-9]+)[-_A-Za-z0-9]{12,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
)


def redact_secrets(text: str) -> tuple[str, bool]:
    """Redact common credential patterns. Returns (redacted_text, changed)."""
    out = text
    for pat in SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out, (out != text)


def redact_value(val: Any) -> Any:
    if isinstance(val, str):
        return redact_secrets(val)[0]
    if isinstance(val, list):
        return [redact_value(v) for v in val]
    if isinstance(val, dict):
        return {k: redact_value(v) for k, v in val.items()}
    return val


def contains_secret(text: str) -> bool:
    return any(p.search(text) for p in SECRET_PATTERNS)


def build_safe_env(
    cfg: dict[str, Any],
    adapter: dict[str, Any],
    extra: dict[str, str] | None = None,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Construct an allowlist-only environment for child agent processes."""
    src = base_env if base_env is not None else os.environ
    allow = set(DEFAULT_ENV_ALLOWLIST)
    allow.update(cfg.get("security", {}).get("env_allow") or [])
    allow.update(adapter.get("env_allow") or [])
    env = {k: v for k, v in src.items() if k in allow}
    if extra:
        env.update(extra)
    return env


def validate_safe_path(base: str | Path, candidate: str | Path, label: str = "path") -> Path:
    base_p = Path(base).resolve()
    cand_p = Path(candidate)
    if not cand_p.is_absolute():
        cand_p = (base_p / cand_p).resolve()
    else:
        cand_p = cand_p.resolve()
    if not safe_inside(base_p, cand_p):
        raise Refused(f"{label} escapes allowed directory ({base_p}): {candidate}")
    return cand_p


def check_nested_delegation(cfg: dict[str, Any], parent_run_id: str | None = None, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Enforce nested delegation disabled-by-default and recursion safeguards."""
    src_env = env if env is not None else os.environ
    active_run = src_env.get("DELEGATE_RUN_ID")
    nested_cfg = cfg.get("nested_delegation") or {}
    enabled = bool(nested_cfg.get("enabled", False))
    current_depth = int(src_env.get("DELEGATE_DEPTH", "0") or "0")
    ancestors = [x for x in src_env.get("DELEGATE_ANCESTOR_RUNS", "").split(",") if x]
    if active_run and not enabled:
        raise Refused("nested delegation is disabled: DELEGATE_RUN_ID is set (running inside a delegated execution)")
    if active_run or parent_run_id:
        max_depth = int(nested_cfg.get("max_depth", 0))
        next_depth = current_depth + 1
        if next_depth > max_depth:
            raise Refused(f"nested delegation depth {next_depth} exceeds max_depth={max_depth}")
        if parent_run_id and parent_run_id in ancestors:
            raise Refused(f"nested delegation cycle detected for ancestor run {parent_run_id}")
        return {
            "depth": next_depth,
            "parent_run_id": parent_run_id or active_run,
            "ancestor_runs": [*ancestors, *( [active_run] if active_run and active_run not in ancestors else [] )],
        }
    return {"depth": 0, "parent_run_id": None, "ancestor_runs": []}
