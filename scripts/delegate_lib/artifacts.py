"""Artifact validation, path safety, secret redaction, budget truncation, and metadata recording."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from .common import Refused, SCHEMA_VERSION, now_iso, sha256_file
from .schemas import load_schema, validate_schema
from .security import redact_secrets, validate_safe_path
from .storage import StorageBackend


def write_bounded_text_artifact(
    path: Path,
    content: str,
    *,
    max_bytes: int,
) -> tuple[bool, bool]:
    """Redact secrets and enforce byte budget before writing text artifact. Returns (redacted, truncated)."""
    redacted_text, was_redacted = redact_secrets(content)
    encoded = redacted_text.encode("utf-8", errors="replace")
    was_truncated = False
    if len(encoded) > max_bytes:
        marker = b"\n[TRUNCATED BY DELEGATE ARTIFACT BUDGET]\n"
        keep = max(0, max_bytes - len(marker))
        encoded = encoded[:keep] + marker
        was_truncated = True
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded)
    return was_redacted, was_truncated


def register_artifact(
    store: StorageBackend,
    run_id: str,
    execution: dict[str, Any],
    artifact_type: str,
    candidate_path: str | Path,
    *,
    source: str = "orchestrator",
    trust: str = "untrusted",
    redacted: bool = False,
    truncated: bool = False,
) -> dict[str, Any]:
    """Validate path inside run directory, build versioned metadata, and record artifact event."""
    rdir = store.run_dir(run_id)
    resolved = validate_safe_path(rdir, candidate_path, label="artifact path")
    rel_path = str(resolved.relative_to(rdir.resolve()))
    meta: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "artifact_id": f"art-{uuid.uuid4().hex[:10]}",
        "run_id": run_id,
        "task_id": execution["task_id"],
        "execution_id": execution["execution_id"],
        "type": artifact_type,
        "path": rel_path,
        "created_at": now_iso(),
        "size": resolved.stat().st_size if resolved.is_file() else None,
        "sha256": sha256_file(resolved) if resolved.is_file() else None,
        "source": source,
        "trust": trust,
        "redacted": redacted,
        "truncated": truncated,
    }
    errs = validate_schema(meta, load_schema("artifact"))
    if errs:
        raise Refused("artifact metadata invalid: " + "; ".join(errs))
    store.emit_event(run_id, "artifact_collected", execution["task_id"], execution["execution_id"], artifact=meta)
    return meta
