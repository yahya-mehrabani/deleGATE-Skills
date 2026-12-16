"""Artifact collection, path containment, hashes, and trust/provenance metadata."""
from __future__ import annotations
import shutil
from pathlib import Path
from typing import Any
from .errors import SecurityError, StateError
from .models import Artifact
from .security import redact_text, safe_artifact_path
from .util import new_id, sha256_file, utc_now

EXTENSION_TYPES = {
    ".patch": "patch", ".diff": "diff", ".py": "source_file", ".js": "source_file",
    ".ts": "source_file", ".rs": "source_file", ".go": "source_file", ".java": "source_file",
    ".md": "documentation", ".txt": "log", ".json": "other", ".xml": "test_report",
    ".html": "documentation", ".png": "media", ".jpg": "media", ".jpeg": "media",
}
SENSITIVE_NAMES = {".env", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", "credentials.json", "secrets.yaml", "secrets.yml"}

class ArtifactManager:
    def __init__(self, config: dict[str, Any], store):
        self.config, self.store = config, store
        self.max_size = int(config.get("execution", {}).get("max_artifact_bytes", 52_428_800))

    def collect_file(self, run_id: str, task_id: str, execution_id: str, source_path: Path, permitted_root: Path, source: str = "agent", trust: str = "untrusted", artifact_type: str | None = None) -> dict[str, Any]:
        source_path = safe_artifact_path(str(source_path), permitted_root, must_exist=True)
        if not source_path.is_file(): raise StateError(f"Artifact is not a regular file: {source_path}")
        if source_path.name.lower() in SENSITIVE_NAMES or source_path.name.lower().endswith((".pem", ".key")):
            raise SecurityError(f"Refusing to collect sensitive-looking file: {source_path.name}")
        size = source_path.stat().st_size
        if size > self.max_size:
            raise SecurityError(f"Artifact exceeds configured maximum size ({size} > {self.max_size})")
        target_dir = self.store.run_dir(run_id) / "artifacts" / execution_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / source_path.name
        if source_path.resolve() == target.resolve():
            if source_path.suffix.lower() in {".txt", ".md", ".json", ".py", ".js", ".ts", ".yaml", ".yml", ".toml", ".patch", ".diff", ".log", ".html", ".xml", ".sh"}:
                target.write_text(redact_text(source_path.read_text(encoding="utf-8", errors="replace"), self.config), encoding="utf-8")
        else:
            suffix = 1
            while target.exists():
                target = target_dir / f"{source_path.stem}-{suffix}{source_path.suffix}"
                suffix += 1
            if source_path.suffix.lower() in {".txt", ".md", ".json", ".py", ".js", ".ts", ".yaml", ".yml", ".toml", ".patch", ".diff", ".log", ".html", ".xml", ".sh"}:
                text = source_path.read_text(encoding="utf-8", errors="replace")
                target.write_text(redact_text(text, self.config), encoding="utf-8")
            else:
                shutil.copyfile(source_path, target)
        rel_path = str(target.relative_to(self.store.run_dir(run_id)))
        item = Artifact(
            artifact_id=new_id("artifact"), run_id=run_id, task_id=task_id,
            execution_id=execution_id, type=artifact_type or EXTENSION_TYPES.get(target.suffix.lower(), "other"),
            path=rel_path, created_at=utc_now(), size_bytes=target.stat().st_size,
            sha256=sha256_file(target), source=source, trust=trust,
        ).to_dict()
        metadata_path = self.store.run_dir(run_id) / "artifacts" / f"{item['artifact_id']}.json"
        from .util import write_json_file
        write_json_file(metadata_path, item)
        execution = self.store.get_execution(run_id, execution_id)
        execution.setdefault("artifacts", []).append(item)
        self.store.update_execution(run_id, execution_id, {"artifacts": execution["artifacts"]})
        task = self.store.get_task(run_id, task_id)
        task.setdefault("artifacts", []).append(item)
        self.store.update_task(run_id, task_id, {"artifacts": task["artifacts"]})
        self.store.append_event(run_id, "artifact.collected", {"artifact_id": item["artifact_id"], "path": rel_path, "trust": trust}, task_id=task_id, execution_id=execution_id)
        return item

    def validate_artifact_reference(self, run_id: str, artifact: dict[str, Any]) -> Path:
        run_dir = self.store.run_dir(run_id)
        path = safe_artifact_path(artifact.get("path", ""), run_dir, must_exist=True)
        if artifact.get("sha256") and sha256_file(path) != artifact["sha256"]:
            raise SecurityError("Artifact hash mismatch")
        return path
