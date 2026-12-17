"""Result contract and independent verification (spec 12).

Result = what an agent reports. Verification = whether independent evidence
supports the reported outcome. They are recorded separately and a `completed`
Result never implies an accepted Task.
"""

import os

from . import state as S
from . import vocabulary as V
from .errors import ValidationError
from .security import redact

REQUIRED_RESULT_FIELDS = [
    "schema_version", "run_id", "task_id", "execution_id", "agent", "runtime",
    "role", "profile", "status", "summary", "artifacts", "evidence",
    "requires_human_review",
]

RESULT_STATUSES = ["completed", "failed", "blocked", "unknown"]

EVIDENCE_SOURCES = [
    "implementing_agent", "independent_tester", "reviewer", "orchestrator",
    "external_tool", "user",
]

VERIFICATION_STATUSES = ["not_verified", "pending", "passed", "failed",
                         "adjudication_required", "waived", "not_required"]


def build_result(execution, parsed, *, output=None):
    """Create a Result record from an execution and adapter-parsed payload."""
    return {
        "schema_version": V.RESULT_SCHEMA_VERSION,
        "run_id": execution["run_id"],
        "task_id": execution["task_id"],
        "execution_id": execution["execution_id"],
        "agent": execution["agent_id"],
        "runtime": execution["runtime_id"],
        "role": execution.get("role"),
        "profile": execution.get("profile"),
        "status": parsed.get("status", "unknown"),
        "summary": redact(parsed.get("summary") or "")[:4000] or None,
        "findings": [redact(f) for f in (parsed.get("findings") or [])
                     if isinstance(f, str)][:50],
        "artifacts": list(execution.get("artifacts") or []),
        "evidence": [],
        "output_stats": {
            "stdout_bytes": (output or {}).get("stdout_bytes"),
            "stderr_bytes": (output or {}).get("stderr_bytes"),
            "stdout_truncated": (output or {}).get("stdout_truncated", False),
            "stderr_truncated": (output or {}).get("stderr_truncated", False),
        },
        "effective_model": parsed.get("effective_model"),
        "effective_effort": parsed.get("effective_effort"),
        "exit_code": execution.get("exit_code"),
        "errors": [redact(e) for e in (parsed.get("errors") or []) if e][:20],
        "requires_human_review": False,
        "created_at": S.now_iso(),
    }


def validate_result(result):
    """Validate a Result against the contract. Returns list of error strings."""
    errors = []
    if not isinstance(result, dict):
        return ["result must be an object"]
    for field in REQUIRED_RESULT_FIELDS:
        if field not in result:
            errors.append("missing required field: %s" % field)
    if errors:
        return errors
    if result["schema_version"] != V.RESULT_SCHEMA_VERSION:
        errors.append("unsupported result schema_version %r" % result["schema_version"])
    if result["status"] not in RESULT_STATUSES:
        errors.append("invalid result status %r" % result["status"])
    for id_field in ("run_id", "task_id", "execution_id"):
        if not isinstance(result[id_field], str) or not result[id_field]:
            errors.append("%s must be a non-empty string" % id_field)
    if result["artifacts"] is not None and not isinstance(result["artifacts"], list):
        errors.append("artifacts must be a list")
    if result["evidence"] is not None and not isinstance(result["evidence"], list):
        errors.append("evidence must be a list")
    for ev in result.get("evidence") or []:
        if not isinstance(ev, dict) or "type" not in ev or "source" not in ev:
            errors.append("evidence entries require 'type' and 'source'")
        elif ev.get("source") not in EVIDENCE_SOURCES:
            errors.append("evidence source %r is not a recognized provenance" % ev.get("source"))
    if not isinstance(result.get("requires_human_review"), bool):
        errors.append("requires_human_review must be a boolean")
    return errors


def validate_result_or_raise(result):
    errors = validate_result(result)
    if errors:
        raise ValidationError(
            "result validation failed: %s" % "; ".join(errors),
            details={"errors": errors},
        )


def make_evidence(evidence_type, description, source, *, reference=None):
    if source not in EVIDENCE_SOURCES:
        raise ValidationError("unknown evidence source %r" % source)
    return {
        "schema_version": V.RESULT_SCHEMA_VERSION,
        "type": evidence_type,
        "description": description,
        "source": source,
        "reference": reference,
        "recorded_at": S.now_iso(),
    }


def record_verification(store, run_id, execution_id, *, verdict, evidence=None,
                        reviewer="orchestrator", notes=None):
    """Record an independent verification outcome for an execution's result.

    Verdicts: passed | failed | adjudication_required | waived | not_required.
    The verification is stored separately from the Result.
    """
    if verdict not in VERIFICATION_STATUSES:
        raise ValidationError("invalid verification verdict %r" % verdict)
    result = store.get_result(run_id, execution_id)
    record = {
        "schema_version": V.RESULT_SCHEMA_VERSION,
        "run_id": run_id,
        "execution_id": execution_id,
        "task_id": result.get("task_id") if result else None,
        "verdict": verdict,
        "reviewer": reviewer,
        "notes": redact(notes) if notes else None,
        "evidence": evidence or [],
        "recorded_at": S.now_iso(),
    }
    path = os.path.join(store.run_dir(run_id), "results",
                        "%s.verification.json" % execution_id)
    S.atomic_write_json(path, record)
    store.record_event(run_id, "verification_completed",
                       task_id=record["task_id"], execution_id=execution_id,
                       payload={"verdict": verdict, "reviewer": reviewer})
    if record["task_id"]:
        def mutate(task):
            task["verification_status"] = verdict
            if evidence:
                task["verification_evidence"] = evidence
        store.update_task(run_id, record["task_id"], mutate)
    return record


def compare_results(results):
    """Summarize agreement across redundant executions.

    Returns a structure for the Skill's adjudication reasoning. Agreement count
    alone is explicitly NOT correctness (spec 10.5).
    """
    completed = [r for r in results if r.get("status") == "completed"]
    failed = [r for r in results if r.get("status") == "failed"]
    summaries = [r.get("summary") for r in completed]
    return {
        "executions": [r.get("execution_id") for r in results],
        "completed": len(completed),
        "failed": len(failed),
        "agreeing_summaries": len(set(summaries)) == 1 and len(summaries) > 1,
        "distinct_summaries": len(set(summaries)),
        "disagreement": len(set(summaries)) > 1,
        "note": "agreement count is evidence for adjudication, not proof of correctness",
    }
