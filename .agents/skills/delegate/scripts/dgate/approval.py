"""Approval records: explicit, operation-specific, plan-hash-bound.

Approvals are the enforcement point for fan-out, integration, destructive
operations, agent authorization, and Herdr session control (spec 10.7, 14.9).
An approval is meaningful only for the exact operation and the exact plan
hash it names; recomputation at gate time detects material plan modification
and invalidates stale approvals.
"""

import os

from . import ids as IDS
from . import planning
from . import state as S
from . import vocabulary as V
from .errors import AuthorizationError, NotFoundError


def make_plan_approval(run_id, plan_hash, *, risk="medium", reason="", requested_by="delegate"):
    approval = S.make_approval(run_id, "plan_execution", risk=risk,
                               requested_by=requested_by)
    approval["plan_hash"] = plan_hash
    approval["reason"] = reason
    return approval


def make_operation_approval(run_id, operation, *, risk="low", reason="",
                            requested_by="delegate", scope=None):
    """Create a non-plan approval record (integration, destructive, trust...)."""
    if operation not in V.APPROVAL_OPERATIONS:
        raise ValueError("unknown approval operation %r" % operation)
    approval = S.make_approval(run_id, operation, risk=risk,
                               requested_by=requested_by)
    approval["reason"] = reason
    approval["scope"] = scope or {}
    return approval


def record_decision(store, run_id, approval_id, decision, decided_by, *, note=None):
    """Persist an approval decision (approved/denied) on an existing record."""
    if decision not in ("approved", "denied"):
        raise ValueError("decision must be 'approved' or 'denied'")
    approval = store.get_approval(run_id, approval_id)
    approval["decision"] = decision
    approval["decided_by"] = decided_by
    approval["decided_at"] = S.now_iso()
    if note:
        approval["note"] = note
    store.save_approval(run_id, approval)
    store.record_event(run_id, "approval_decision",
                       task_id=None, execution_id=None,
                       payload={"approval_id": approval_id,
                                "operation": approval.get("operation"),
                                "decision": decision,
                                "plan_hash": approval.get("plan_hash"),
                                "decided_by": decided_by})
    return approval


def has_valid_plan_approval(store, run_id, plan_hash):
    """Return the matching approved record for (operation, plan_hash) or None.

    The approval must be granted AND its recorded plan_hash must equal the
    currently computed hash of the run's plan. Any material plan modification
    changes the hash and therefore invalidates every prior plan approval.
    """
    approvals = store.list_approvals(run_id)
    for approval in approvals:
        if approval.get("operation") != "plan_execution":
            continue
        if approval.get("decision") != "approved":
            continue
        if approval.get("plan_hash") and approval.get("plan_hash") == plan_hash:
            return approval
    return None


def require_plan_approval(store, run_id, plan, policy, *, risk_info=None,
                          approved_plan_hash=None):
    """Enforce the plan approval gate (fixes zed A-02: `auto` never skips).

    - policy "always": a valid matching approval is required.
    - policy "auto":   required when the risk classification is medium or
      above (approval_recommended); low-risk plans pass with a recorded note.
    - policy "never":  allowed by configuration, but a denied approval still
      blocks execution (an explicit human refusal outranks policy).

    `approved_plan_hash` is the hash recorded on the run when the approval
    flow started. A matching approval whose hash differs from the currently
    computed hash proves the plan was materially modified after approval and
    invalidates it.

    Raises AuthorizationError when required approval is missing, stale
    (plan hash mismatch), or explicitly denied.
    """
    from .errors import AuthorizationError  # local import to avoid cycles
    ph = planning.plan_hash(plan)
    approved_hash = approved_plan_hash or ph
    approvals = store.list_approvals(run_id)
    denied = [a for a in approvals
              if a.get("operation") == "plan_execution"
              and a.get("decision") == "denied"
              and (not a.get("plan_hash") or a.get("plan_hash") in (approved_hash, ph))]
    if denied:
        raise AuthorizationError(
            "plan execution was explicitly denied for run %s (plan hash %s); "
            "a denial is not overridden by policy" % (run_id, ph),
            details={"plan_hash": ph})
    # Match approvals against the hash that was actually approved, then
    # verify it still equals the current plan hash.
    matching = [a for a in approvals
                if a.get("operation") == "plan_execution"
                and a.get("decision") == "approved"
                and a.get("plan_hash") == approved_hash]
    if matching and ph != approved_hash:
        raise AuthorizationError(
            "plan approval for run %s is bound to plan hash %s but the current "
            "plan hash is %s; the plan was materially modified after approval "
            "and the approval is invalid — re-approve the current plan"
            % (run_id, approved_hash, ph),
            details={"approved_hash": approved_hash, "current_hash": ph})
    if matching:
        return {"required": True, "satisfied": True,
                "approval_id": matching[0]["approval_id"], "plan_hash": ph}
    if ph != approved_hash and any(
            a.get("operation") == "plan_execution"
            and a.get("decision") == "approved"
            and a.get("plan_hash") for a in approvals):
        # An approval exists for a different hash than the run recorded.
        stale = [a for a in approvals
                 if a.get("operation") == "plan_execution"
                 and a.get("decision") == "approved" and a.get("plan_hash")]
        raise AuthorizationError(
            "plan approval for run %s is bound to plan hash %s but the current "
            "plan hash is %s; the plan was materially modified after approval "
            "and the approval is invalid — re-approve the current plan"
            % (run_id, stale[0].get("plan_hash"), ph),
            details={"approved_hash": stale[0].get("plan_hash"), "current_hash": ph})
    recommended = (risk_info or {}).get("approval_recommended")
    if policy == "auto" and not recommended:
        return {"required": False, "satisfied": True, "approval_id": None,
                "plan_hash": ph,
                "note": "low-risk plan under auto policy; no approval record required"}
    raise AuthorizationError(
        "run %s requires plan approval bound to plan hash %s before execution "
        "(policy: %s); present the plan preview, then record an approval with "
        "that hash" % (run_id, ph, policy),
        details={"plan_hash": ph, "policy": policy})


def require_operation_approval(store, run_id, operation, *, scope=None):
    """Require an approved record for an exact operation (spec 14.9).

    `scope` further narrows matching (e.g. a specific worktree path); a
    scoped approval only satisfies a request whose scope is fully covered.
    """
    approvals = store.list_approvals(run_id)
    for approval in approvals:
        if approval.get("operation") != operation:
            continue
        if approval.get("decision") != "approved":
            continue
        approved_scope = approval.get("scope") or {}
        if scope:
            if any(approved_scope.get(k) not in (None, v) for k, v in scope.items()):
                continue
        return approval
    raise AuthorizationError(
        "explicit approval for operation %r is required for run %s; approval "
        "for one operation never authorizes unrelated operations"
        % (operation, run_id),
        details={"operation": operation})
