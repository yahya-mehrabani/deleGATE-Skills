"""Result contract validation (spec §12).

A Result is what the agent reports; Verification is independent evidence.
A missing, malformed or unvalidated result is never treated as success.
"""

from .errors import ResultValidationError

RESULT_SCHEMA_VERSION = "1.0"

REQUIRED_FIELDS = [
    "schema_version", "run_id", "task_id", "execution_id", "agent", "runtime",
    "role", "profile", "status", "summary",
]
ALLOWED_STATUSES = ["completed", "failed", "blocked"]
ARTIFACT_TYPES = [
    "diff", "patch", "source_file", "test_report", "build_report", "log",
    "research_report", "review_report", "documentation", "screenshot", "other",
]
EVIDENCE_ORIGINS = [
    "implementing_agent", "independent_tester", "reviewer", "orchestrator", "external_tool",
]


def validate_result(result):
    """Validate a result record. Returns list of error strings (empty = valid)."""
    errors = []
    if not isinstance(result, dict):
        return ["result must be a JSON object"]
    for field in REQUIRED_FIELDS:
        value = result.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            errors.append(f"missing required field: {field}")
    if result.get("schema_version") != RESULT_SCHEMA_VERSION:
        errors.append(f"schema_version must be {RESULT_SCHEMA_VERSION!r}, got {result.get('schema_version')!r}")
    if result.get("status") not in ALLOWED_STATUSES:
        errors.append(f"status must be one of {ALLOWED_STATUSES}, got {result.get('status')!r}")
    for artifact in result.get("artifacts") or []:
        if not isinstance(artifact, dict):
            errors.append("artifacts entries must be objects")
            continue
        if artifact.get("type") not in ARTIFACT_TYPES:
            errors.append(f"artifact type {artifact.get('type')!r} not in {ARTIFACT_TYPES}")
        if not artifact.get("path"):
            errors.append("artifact entry missing path")
        else:
            path = str(artifact["path"])
            if path.startswith("/") or ".." in path.replace("\\", "/").split("/"):
                errors.append(f"artifact path must be run-relative and must not traverse: {path}")
    for evidence in result.get("evidence") or []:
        if not isinstance(evidence, dict):
            errors.append("evidence entries must be objects")
            continue
        if not evidence.get("description"):
            errors.append("evidence entry missing description")
        if evidence.get("origin") and evidence["origin"] not in EVIDENCE_ORIGINS:
            errors.append(f"evidence origin {evidence['origin']!r} not in {EVIDENCE_ORIGINS}")
    if not isinstance(result.get("requires_human_review", False), bool):
        errors.append("requires_human_review must be a boolean")
    return errors


def build_result(run_id, task_id, execution_id, agent, runtime, role, profile,
                 status, summary, artifacts=None, evidence=None,
                 requires_human_review=False, findings=None):
    result = {
        "schema_version": RESULT_SCHEMA_VERSION,
        "run_id": run_id,
        "task_id": task_id,
        "execution_id": execution_id,
        "agent": agent,
        "runtime": runtime,
        "role": role,
        "profile": profile,
        "status": status,
        "summary": (summary or "")[:8000],
        "artifacts": artifacts or [],
        "evidence": evidence or [],
        "requires_human_review": bool(requires_human_review),
    }
    if findings:
        result["findings"] = findings
    return result


def record_result(store, execution, parsed, config):
    """Attach a validated result to an execution; invalid results are recorded
    with result_validation.errors and never accepted silently."""
    run_id = execution["run_id"]
    task = store.get_task(run_id, execution["task_id"])
    artifacts = []
    for declared in (parsed or {}).get("artifacts_declared") or []:
        artifacts.append({"type": declared.get("type", "other"), "path": declared.get("path", "")})
    result = build_result(
        run_id=run_id,
        task_id=execution["task_id"],
        execution_id=execution["execution_id"],
        agent=execution["agent"],
        runtime=execution["runtime"],
        role=execution.get("role") or "none",
        profile=execution.get("profile") or "none",
        status=parsed.get("status", "failed") if parsed else "failed",
        summary=parsed.get("summary", "") if parsed else "",
        artifacts=artifacts,
        evidence=[
            {
                "type": "agent_report",
                "description": (parsed or {}).get("summary", "")[:500],
                "origin": "implementing_agent",
                "source": execution["agent"],
            }
        ] if parsed else [],
        requires_human_review=bool(config.get("security", {}).get("untrusted_agent_output", True)),
        findings=(parsed or {}).get("findings"),
    )
    errors = validate_result(result)
    validation = {"valid": not errors, "errors": errors, "validated_at": None}
    if not errors:
        import time as _time

        validation["validated_at"] = _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime())
    updated = store.update_execution(
        run_id, execution["execution_id"],
        fields={"result": result, "result_validation": validation},
        event="result_recorded" if not errors else "warning",
        event_payload={"valid": not errors, "errors": errors[:5]},
    )
    from . import events as events_lib

    if errors:
        events_lib.append_event(
            store.run_dir(run_id), run_id, "result_validated",
            {"valid": False, "errors": errors}, task_id=execution["task_id"],
            execution_id=execution["execution_id"],
        )
    else:
        events_lib.append_event(
            store.run_dir(run_id), run_id, "result_validated",
            {"valid": True}, task_id=execution["task_id"],
            execution_id=execution["execution_id"],
        )
    return updated, errors
