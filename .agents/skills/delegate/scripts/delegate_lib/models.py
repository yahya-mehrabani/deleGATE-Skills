"""Versioned Delegate data contracts represented as validated dataclasses."""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Any
from pathlib import PurePosixPath
import re
from .errors import StateError
from .util import utc_now

SCHEMA_VERSION = "1.0"
ARTIFACT_TYPES = {"diff", "patch", "source_file", "test_report", "build_report", "log", "research_report", "review_report", "documentation", "media", "other"}
RESULT_STATUSES = {"completed", "failed", "blocked", "timed_out", "cancelled", "invalid", "unknown"}
VERIFICATION_STATUSES = {"passed", "failed", "inconclusive", "not_run"}


def _validate_evidence_item(item: Any, label: str = "Evidence") -> None:
    if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key].strip() for key in ("type", "description", "source")):
        raise StateError(f"{label} must contain non-empty type, description, and source fields")
    if item.get("verified") is not None and not isinstance(item.get("verified"), bool):
        raise StateError(f"{label}.verified must be a boolean or null")
    if item.get("command") is not None and (not isinstance(item["command"], list) or not item["command"] or not all(isinstance(part, str) for part in item["command"])):
        raise StateError(f"{label}.command must be a non-empty argv array")
    if item.get("exit_code") is not None and not isinstance(item.get("exit_code"), int):
        raise StateError(f"{label}.exit_code must be an integer or null")

@dataclass
class Evidence:
    type: str
    description: str
    source: str
    verified: bool | None = None
    command: list[str] | None = None
    exit_code: int | None = None
    timestamp: str = field(default_factory=utc_now)
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

@dataclass
class Artifact:
    artifact_id: str
    run_id: str
    task_id: str
    execution_id: str
    type: str
    path: str
    created_at: str
    source: str
    trust: str
    size_bytes: int | None = None
    sha256: str | None = None
    schema_version: str = SCHEMA_VERSION

    def validate(self) -> None:
        if self.schema_version != SCHEMA_VERSION:
            raise StateError(f"Unsupported Artifact schema version: {self.schema_version}")
        if not all((self.artifact_id, self.run_id, self.task_id, self.execution_id, self.type, self.path, self.source)):
            raise StateError("Artifact metadata is missing a required field")
        if self.type not in ARTIFACT_TYPES:
            raise StateError(f"Invalid artifact type: {self.type}")
        normalized = self.path.replace("\\", "/")
        relative = PurePosixPath(normalized)
        if relative.is_absolute() or any(part in {"..", ""} for part in relative.parts) or re.match(r"^[A-Za-z]:", normalized):
            raise StateError("Artifact path must be relative and cannot contain traversal components")
        if self.trust not in {"trusted", "untrusted", "derived", "verified"}:
            raise StateError(f"Invalid artifact trust classification: {self.trust}")
        if self.size_bytes is not None and (not isinstance(self.size_bytes, int) or self.size_bytes < 0):
            raise StateError("Artifact size_bytes must be a non-negative integer or null")
        if self.sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise StateError("Artifact sha256 must be a lowercase SHA-256 hex digest")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)

@dataclass
class Result:
    run_id: str
    task_id: str
    execution_id: str
    agent: str
    runtime: str
    role: str | list[str]
    profile: str | list[str]
    status: str
    summary: str
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    requires_human_review: bool = True
    schema_version: str = SCHEMA_VERSION
    requested_model: str | None = None
    effective_model: str | None = None
    requested_effort: str | None = None
    effective_effort: str | None = None
    warnings: list[str] = field(default_factory=list)
    error: dict[str, Any] | None = None
    created_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        required = (self.run_id, self.task_id, self.execution_id, self.agent, self.runtime, self.role, self.profile, self.status, self.summary)
        if not all(required):
            raise StateError("Result is missing one or more required fields")
        if self.schema_version != SCHEMA_VERSION:
            raise StateError(f"Unsupported Result schema version: {self.schema_version}")
        if self.status not in RESULT_STATUSES:
            raise StateError(f"Invalid Result status: {self.status}")
        if not isinstance(self.role, (str, list)) or (isinstance(self.role, list) and (not self.role or not all(isinstance(x, str) and x for x in self.role))):
            raise StateError("Result role must be a non-empty string or array of strings")
        if not isinstance(self.profile, (str, list)) or (isinstance(self.profile, list) and (not self.profile or not all(isinstance(x, str) and x for x in self.profile))):
            raise StateError("Result profile must be a non-empty string or array of strings")
        if not isinstance(self.requires_human_review, bool):
            raise StateError("Result requires_human_review must be a boolean")
        if not isinstance(self.artifacts, list) or not isinstance(self.evidence, list):
            raise StateError("Result artifacts and evidence must be arrays")
        for index, item in enumerate(self.artifacts):
            if not isinstance(item, dict):
                raise StateError("Result contains non-object Artifact metadata")
            required = ("artifact_id", "run_id", "task_id", "execution_id", "type", "path", "created_at", "source", "trust")
            if any(not item.get(key) for key in required):
                raise StateError("Result contains incomplete Artifact metadata")
            artifact = Artifact(
                artifact_id=item["artifact_id"], run_id=item["run_id"], task_id=item["task_id"],
                execution_id=item["execution_id"], type=item["type"], path=item["path"],
                created_at=item["created_at"], source=item["source"], trust=item["trust"],
                size_bytes=item.get("size_bytes"), sha256=item.get("sha256"), schema_version=item.get("schema_version", ""),
            )
            artifact.validate()
            if (artifact.run_id, artifact.task_id, artifact.execution_id) != (self.run_id, self.task_id, self.execution_id):
                raise StateError("Result Artifact provenance does not match the originating Run, Task, and Execution")
        for index, item in enumerate(self.evidence):
            _validate_evidence_item(item, f"Result evidence[{index}]")
        if self.requested_model is not None and not isinstance(self.requested_model, str):
            raise StateError("Result requested_model must be a string or null")
        if self.effective_model is not None and not isinstance(self.effective_model, str):
            raise StateError("Result effective_model must be a string or null")
        if self.requested_effort is not None and not isinstance(self.requested_effort, str):
            raise StateError("Result requested_effort must be a string or null")
        if self.effective_effort is not None and not isinstance(self.effective_effort, str):
            raise StateError("Result effective_effort must be a string or null")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Result":
        required = ("schema_version", "run_id", "task_id", "execution_id", "agent", "runtime", "role", "profile", "status", "summary", "artifacts", "evidence", "requires_human_review")
        missing = [key for key in required if key not in data]
        if missing:
            raise StateError("Result is missing required contract fields: " + ", ".join(missing))
        try:
            result = cls(
                run_id=data["run_id"], task_id=data["task_id"], execution_id=data["execution_id"],
                agent=data["agent"], runtime=data["runtime"], role=data["role"], profile=data["profile"],
                status=data["status"], summary=data["summary"], artifacts=data["artifacts"], evidence=data["evidence"],
                requires_human_review=data["requires_human_review"], schema_version=data["schema_version"],
                requested_model=data.get("requested_model"), effective_model=data.get("effective_model"),
                requested_effort=data.get("requested_effort"), effective_effort=data.get("effective_effort"),
                warnings=data.get("warnings", []), error=data.get("error"), created_at=data.get("created_at", utc_now()),
            )
        except (KeyError, TypeError) as exc:
            raise StateError(f"Cannot construct Result contract: {exc}") from exc
        result.validate()
        return result

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)

@dataclass
class Verification:
    run_id: str
    task_id: str
    execution_id: str
    status: str
    evidence: list[dict[str, Any]]
    verifier: str = "delegate-orchestrator"
    created_at: str = field(default_factory=utc_now)
    schema_version: str = SCHEMA_VERSION

    def validate(self) -> None:
        if self.schema_version != SCHEMA_VERSION:
            raise StateError(f"Unsupported Verification schema version: {self.schema_version}")
        if self.status not in VERIFICATION_STATUSES:
            raise StateError(f"Invalid verification status: {self.status}")
        if not self.run_id or not self.task_id or not self.execution_id:
            raise StateError("Verification is missing traceability IDs")
        if not isinstance(self.evidence, list):
            raise StateError("Verification evidence must be an array")
        for index, item in enumerate(self.evidence):
            _validate_evidence_item(item, f"Verification evidence[{index}]")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Verification":
        required = ("schema_version", "run_id", "task_id", "execution_id", "status", "evidence")
        missing = [key for key in required if key not in data]
        if missing:
            raise StateError("Verification is missing required contract fields: " + ", ".join(missing))
        record = cls(
            run_id=data["run_id"], task_id=data["task_id"], execution_id=data["execution_id"],
            status=data["status"], evidence=data["evidence"], verifier=data.get("verifier", "delegate-orchestrator"),
            created_at=data.get("created_at", utc_now()), schema_version=data["schema_version"],
        )
        record.validate()
        return record

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)

@dataclass
class Capability:
    id: str
    display_name: str
    executable: str
    adapter_version: str
    cli_version: str | None
    discovered: bool
    installed: bool
    authenticated: bool | None
    supported: bool
    authorized: bool
    runtimes: dict[str, str]
    execution: dict[str, str]
    models: dict[str, Any]
    efforts: dict[str, Any]
    permission_profile: str
    limitations: list[str] = field(default_factory=list)
    help_digest: str | None = None
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

@dataclass
class RuntimeCapability:
    id: str
    available: bool
    authorized: bool
    compatible: bool | None
    capabilities: dict[str, str]
    limitations: list[str] = field(default_factory=list)
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
