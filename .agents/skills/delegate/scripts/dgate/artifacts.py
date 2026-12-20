"""Artifact collection and metadata (spec 12.4, 12.5).

Artifacts live under the run directory (`artifacts/`); every artifact gets
versioned metadata with provenance and a trust classification. Paths are
validated against the run directory; sizes are capped by `limits.
max_artifact_bytes`; content is scanned for credential-shaped strings.
"""

import os

from . import state as S
from .errors import ValidationError
from .security import contains_secret, file_hash, redact, resolve_within


def _run_artifacts_dir(store, run_id):
    return os.path.join(store.run_dir(run_id), "artifacts")


def collect(store, run_id, task_id, execution_id, src_path, artifact_type,
            *, source="orchestrator", trust="agent_generated", name=None,
            limits=None):
    """Copy a produced file into the run's artifacts directory with metadata."""
    limits = limits or {}
    max_bytes = limits.get("max_artifact_bytes", 52428800)
    src = os.path.abspath(src_path)
    if not os.path.isfile(src):
        raise ValidationError("artifact source not found: %s" % src_path)
    size = os.path.getsize(src)
    if size > max_bytes:
        raise ValidationError(
            "artifact exceeds max_artifact_bytes (%d > %d): %s" % (size, max_bytes, src_path))
    artifacts_dir = _run_artifacts_dir(store, run_id)
    rel = os.path.join(execution_id, name or os.path.basename(src))
    dest = resolve_within(artifacts_dir, rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(src, "rb") as fin, open(dest, "wb") as fout:
        while True:
            chunk = fin.read(65536)
            if not chunk:
                break
            fout.write(chunk)
    meta = S.make_artifact(
        run_id, task_id, execution_id, artifact_type,
        os.path.join("artifacts", execution_id, name or os.path.basename(src)),
        source=source, trust=trust, size=size, sha256=file_hash(dest),
    )
    warnings = []
    if artifact_type in ("log", "transcript", "prompt", "result") or trust == "agent_generated":
        try:
            with open(dest, "r", encoding="utf-8", errors="replace") as fh:
                sample = fh.read(262144)
            if contains_secret(sample):
                warnings.append(
                    "artifact %s contains credential-shaped content; redacted copy "
                    "recommended before sharing outside this machine" % meta["artifact_id"])
        except OSError:
            pass
    return meta, dest, warnings


def collect_inline(store, run_id, task_id, execution_id, text, artifact_type,
                   *, source="orchestrator", trust="agent_generated", name,
                   limits=None):
    """Persist inline text (e.g. a composed prompt or parsed summary) as an artifact."""
    limits = limits or {}
    max_bytes = limits.get("max_artifact_bytes", 52428800)
    data = redact(text) if trust == "agent_generated" else text
    encoded = data.encode("utf-8")
    if len(encoded) > max_bytes:
        raise ValidationError("inline artifact exceeds max_artifact_bytes")
    artifacts_dir = _run_artifacts_dir(store, run_id)
    rel = os.path.join(execution_id, name)
    dest = resolve_within(artifacts_dir, rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", encoding="utf-8") as fh:
        fh.write(data)
    meta = S.make_artifact(
        run_id, task_id, execution_id, artifact_type,
        os.path.join("artifacts", execution_id, name),
        source=source, trust=trust, size=len(encoded), sha256=file_hash(dest),
    )
    return meta, dest, []


def attach(store, run_id, task_id, execution_id, meta):
    """Record artifact metadata on the execution and task records."""
    def mutate_execution(ex):
        ex.setdefault("artifacts", []).append({
            "artifact_id": meta["artifact_id"], "type": meta["type"],
            "path": meta["path"], "trust": meta["trust"], "sha256": meta["sha256"],
        })
    store.update_execution(run_id, execution_id, mutate)

    def mutate_task(task):
        task.setdefault("artifacts", []).append({
            "artifact_id": meta["artifact_id"], "type": meta["type"],
            "path": meta["path"], "execution_id": execution_id,
        })
    store.update_task(run_id, task_id, mutate_task)


def list_artifacts(store, run_id, task_id=None):
    d = _run_artifacts_dir(store, run_id)
    found = []
    for root, _dirs, files in os.walk(d):
        for fname in files:
            path = os.path.join(root, fname)
            rel = os.path.relpath(path, store.run_dir(run_id))
            parts = rel.split(os.sep)
            exec_id = parts[1] if len(parts) > 2 else None
            if task_id is not None:
                pass
            found.append({"path": rel, "size": os.path.getsize(path), "execution_id": exec_id})
    return sorted(found, key=lambda a: a["path"])
