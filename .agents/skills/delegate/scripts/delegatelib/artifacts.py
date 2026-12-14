"""Artifact collection with metadata, integrity, and path safety (spec §12.4-12.6)."""

import hashlib
import os
import shutil
import time

from . import events as events_lib
from . import ids as ids_lib
from .atomicio import write_json_atomic
from .errors import UsageError
from .paths import safe_resolve

ARTIFACT_TYPES = [
    "diff", "patch", "source_file", "test_report", "build_report", "log",
    "research_report", "review_report", "documentation", "screenshot", "other",
]
TRUST_LEVELS = ["untrusted", "orchestrator_verified", "user_provided"]


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def collect_artifact(store, config, run_id, task_id, execution_id, artifact_type,
                     source_path=None, content=None, name=None, trust="untrusted",
                     redact=None):
    """Copy content into the run's artifacts dir and record metadata.

    Paths are validated against the run dir (no traversal). Text artifacts are
    redacted before persistence when security.redaction is enabled.
    Returns the artifact metadata record.
    """
    if artifact_type not in ARTIFACT_TYPES:
        raise UsageError(f"unknown artifact type {artifact_type!r}; expected one of {ARTIFACT_TYPES}")
    if trust not in TRUST_LEVELS:
        raise UsageError(f"unknown trust classification {trust!r}")
    run_dir = store.require_run_dir(run_id)
    security = config.get("security") or {}
    if redact is None:
        redact = bool(security.get("redaction", True))
    max_bytes = (config.get("resources") or {}).get("max_artifact_bytes") or 10485760

    artifacts_root = safe_resolve(run_dir, os.path.join("artifacts", task_id or "_run", execution_id or "_misc"))
    os.makedirs(artifacts_root, exist_ok=True)
    file_name = os.path.basename(name or (source_path or "artifact.bin"))
    if not file_name or file_name in (".", "..") or ".." in file_name or "/" in name or "\\" in name:
        raise UsageError(
            f"artifact name must be a plain file name (no paths, no traversal): {name!r}"
        )
    target = safe_resolve(artifacts_root, file_name)

    if content is not None:
        text = content if isinstance(content, str) else content.decode("utf-8", errors="replace")
        if redact:
            from . import redact as redact_lib

            text = redact_lib.redact_text(text)
        data = text.encode("utf-8")
        if len(data) > max_bytes:
            data = data[:max_bytes] + b"\n... [ARTIFACT TRUNCATED AT max_artifact_bytes]"
        with open(target, "wb") as handle:
            handle.write(data)
        source = source_path or "orchestrator"
    elif source_path:
        abs_source = os.path.abspath(source_path)
        if not os.path.isfile(abs_source):
            raise UsageError(f"artifact source does not exist: {source_path}")
        if redact and _is_text_file(abs_source):
            with open(abs_source, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read(max_bytes + 1)
            if redact:
                from . import redact as redact_lib

                text = redact_lib.redact_text(text)
            if len(text.encode("utf-8")) > max_bytes:
                text = text[: max_bytes - 64] + "\n... [ARTIFACT TRUNCATED AT max_artifact_bytes]"
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(text)
        else:
            size = os.path.getsize(abs_source)
            if size > max_bytes:
                raise UsageError(
                    f"artifact exceeds max_artifact_bytes ({size} > {max_bytes}); "
                    "truncate or raise the limit explicitly"
                )
            shutil.copyfile(abs_source, target)
        source = abs_source
    else:
        raise UsageError("artifact needs either content or source_path")

    size = os.path.getsize(target)
    sha = _hash_file(target)
    metadata = {
        "artifact_id": ids_lib.new_artifact_id(),
        "run_id": run_id,
        "task_id": task_id,
        "execution_id": execution_id,
        "type": artifact_type,
        "path": os.path.relpath(target, run_dir),
        "created_at": _now(),
        "size": size,
        "sha256": sha,
        "source": source,
        "trust": trust,
    }
    write_json_atomic(target + ".meta.json", metadata)
    events_lib.append_event(
        run_dir, run_id, "artifact_collected",
        {"artifact_id": metadata["artifact_id"], "type": artifact_type, "path": metadata["path"]},
        task_id=task_id, execution_id=execution_id,
    )
    if task_id:
        task = store.get_task(run_id, task_id)
        task.setdefault("artifacts", []).append(metadata)
        store.update_task(run_id, task_id, fields={"artifacts": task["artifacts"]})
    return metadata


def list_artifacts(run_dir, task_id=None):
    artifacts = []
    root = os.path.join(run_dir, "artifacts")
    for dirpath, _dirnames, filenames in os.walk(root):
        for file_name in filenames:
            if file_name.endswith(".meta.json"):
                meta_path = os.path.join(dirpath, file_name)
                try:
                    from .atomicio import read_json

                    meta = read_json(meta_path)
                except Exception:
                    continue
                if task_id is None or meta.get("task_id") == task_id:
                    artifacts.append(meta)
    return artifacts


def _hash_file(path):
    sha = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            sha.update(chunk)
    return sha.hexdigest()


def _is_text_file(path):
    try:
        with open(path, "rb") as handle:
            chunk = handle.read(4096)
        return b"\x00" not in chunk
    except OSError:
        return False
