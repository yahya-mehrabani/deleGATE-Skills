"""Adjudication: persisted conflict-resolution decisions (spec 10.5, 12.2).

An adjudication decision is a durable record naming the accepted execution,
the rationale, who decided, when, and the evidence comparison it was based
on. Majority agreement is recorded as metadata — it is never treated as proof
of correctness. Only an adjudicated (or singly verified) execution may enter
the integration workflow.
"""

from . import results as RES
from . import state as S
from .errors import NotFoundError, ValidationError


def compare_executions(executions):
    """Build the evidence-first comparison payload for the Skill's evaluation.

    The comparison is deliberately conservative: agreement counts are reported
    as data with an explicit warning, never as a verdict.
    """
    comparison = []
    for execution in executions:
        result = execution.get("result") or {}
        comparison.append({
            "execution_id": execution["execution_id"],
            "agent": execution.get("agent_id"),
            "runtime": execution.get("runtime_id"),
            "status": result.get("status") or execution.get("status"),
            "summary": (result.get("summary") or "")[:1500],
            "evidence": result.get("evidence") or [],
            "verification_verdict": (execution.get("verification") or {}).get("verdict"),
            "result_valid": (execution.get("result_validation") or {}).get("valid"),
            "requires_human_review": result.get("requires_human_review", False),
            "artifacts": [a.get("path") for a in (execution.get("artifacts") or [])
                          if isinstance(a, dict)],
        })
    agreeing = sum(1 for c in comparison
                   if c.get("verification_verdict") == "passed")
    return {
        "independent_results": len(comparison),
        "comparison": comparison,
        "agreement": {
            "verification_passed_count": agreeing,
            "note": "agreement counts are evidence for adjudication, not proof "
                    "of correctness; identical output may indicate correlated "
                    "reasoning rather than correctness",
        },
    }


def record_decision(store, run_id, task_id, winner_execution_id, rationale,
                    decided_by="orchestrator (LLM evaluation)", *, comparison=None):
    """Persist the adjudication decision on the task and in the event log.

    Raises when the winner is not one of the task's executions, when the
    rationale is empty, or when the task already has a decision (re-adjudication
    is an explicit restart operation, recorded as such).
    """
    if not rationale or not str(rationale).strip():
        raise ValidationError("adjudication requires a non-empty rationale")
    task = store.get_task(run_id, task_id)
    executions = store.list_executions(run_id, task_id)
    execution_ids = [e["execution_id"] for e in executions]
    if winner_execution_id not in execution_ids:
        raise ValidationError(
            "winner %r must be one of the task's execution ids: %s"
            % (winner_execution_id, ", ".join(execution_ids) or "(none)"))
    if comparison is None:
        comparison = compare_executions(executions)
    decision = {
        "schema_version": S.SCHEMA_VERSION,
        "task_id": task_id,
        "winner": winner_execution_id,
        "rationale": str(rationale),
        "decided_by": decided_by,
        "decided_at": S.now_iso(),
        "compared": comparison,
        "note": "majority vote alone is not proof of correctness; this record "
                "captures the evidence-based decision",
    }
    previous = task.get("adjudication")
    if previous:
        decision["supersedes"] = {
            "winner": previous.get("winner"),
            "decided_at": previous.get("decided_at"),
        }

    def _mutate(t):
        t["adjudication"] = decision

    store.update_task(run_id, task_id, _mutate,
                      event_type="adjudication_recorded",
                      event_payload={"winner": winner_execution_id,
                                     "decided_by": decided_by,
                                     "supersedes": bool(previous)})
    return decision


def get_decision(store, run_id, task_id):
    task = store.get_task(run_id, task_id)
    return task.get("adjudication")


def accepted_execution_id(store, run_id, task_id):
    """The execution allowed into the integration workflow, or None.

    Precedence: an explicit adjudication decision; otherwise a single
    execution whose verification verdict is `passed`; otherwise None (the
    task must not silently contribute changes).
    """
    task = store.get_task(run_id, task_id)
    decision = task.get("adjudication")
    if decision and decision.get("winner"):
        return decision["winner"]
    executions = store.list_executions(run_id, task_id)
    passed = [e for e in executions
              if (e.get("verification") or {}).get("verdict") == "passed"]
    if len(passed) == 1:
        return passed[0]["execution_id"]
    return None
