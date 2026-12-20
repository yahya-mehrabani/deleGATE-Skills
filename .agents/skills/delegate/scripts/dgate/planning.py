"""Planning contracts: plan validation, canonical plan hashing, risk
classification, and plan preview generation.

The plan is the approval boundary. Every approval for plan execution is bound
to the canonical hash of the exact task graph that was approved; recomputing
the hash at execution time detects any material modification (spec 10.6-10.7).
"""

import hashlib
import json
import re

from . import vocabulary as V

PLAN_TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

TASK_MODES = ("single", "redundant", "parallel")
RISK_LEVELS = ("low", "medium", "high", "critical")

# Canonical per-task fields that participate in the plan hash. Everything else
# in a task spec (free-text descriptions, notes) is preview material, not part
# of the approved identity.
_HASH_TASK_FIELDS = [
    "id", "dependencies", "profile", "roles", "eligible_agents", "agents",
    "mode", "redundancy_count", "isolation", "requested_model",
    "requested_effort", "runtime", "verification",
]


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def validate_plan(plan):
    """Structural validation of a plan document (Skill-produced).

    Returns a list of error strings; empty means valid.
    """
    errors = []
    if not isinstance(plan, dict):
        return ["plan must be an object"]
    if plan.get("schema_version") not in (None, V.PLAN_SCHEMA_VERSION):
        errors.append("unsupported plan schema_version %r" % plan.get("schema_version"))
    tasks = plan.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        errors.append("plan.tasks must be a non-empty list")
        return errors
    seen = set()
    for i, task in enumerate(tasks):
        tid = task.get("id") or task.get("task_id")
        if not tid or not PLAN_TASK_ID_RE.match(str(tid)):
            errors.append("tasks[%d]: id %r must match %s" % (i, tid, PLAN_TASK_ID_RE.pattern))
        elif tid in seen:
            errors.append("tasks[%d]: duplicate id %r" % (i, tid))
        seen.add(tid)
        if not task.get("description"):
            errors.append("tasks[%d] (%s): description is required" % (i, tid))
        mode = task.get("mode", "single")
        if mode not in TASK_MODES:
            errors.append("tasks[%d] (%s): invalid mode %r" % (i, tid, mode))
        for dep in task.get("dependencies") or []:
            if dep not in seen:
                errors.append("tasks[%d] (%s): depends on unknown/unordered task %r"
                              % (i, tid, dep))
        if task.get("redundancy_count") is not None and \
                (not isinstance(task["redundancy_count"], int)
                 or isinstance(task["redundancy_count"], bool)
                 or task["redundancy_count"] < 2):
            errors.append("tasks[%d] (%s): redundancy_count must be an integer >= 2"
                          % (i, tid))
        isolation = task.get("isolation")
        if isolation is not None and isolation not in ("worktree", "shared"):
            errors.append("tasks[%d] (%s): isolation must be 'worktree' or 'shared'"
                          % (i, tid))
        profile = task.get("profile")
        if profile is not None and profile not in V.KNOWN_PROFILE_IDS:
            errors.append("tasks[%d] (%s): unknown profile %r" % (i, tid, profile))
        for role in task.get("roles") or []:
            if role not in V.KNOWN_ROLE_IDS:
                errors.append("tasks[%d] (%s): unknown role %r" % (i, tid, role))
        for agent_id in task.get("eligible_agents") or task.get("agents") or []:
            if agent_id not in V.KNOWN_AGENT_IDS:
                errors.append("tasks[%d] (%s): unsupported agent %r" % (i, tid, agent_id))
    return errors


def task_hash_fields(task):
    """Extract the canonical hash-relevant fields of one task spec."""
    out = {}
    for field in _HASH_TASK_FIELDS:
        if field in task and task[field] is not None:
            value = task[field]
            if field == "id":
                value = str(value)
            elif isinstance(value, list):
                value = sorted(str(v) for v in value)
            out[field] = value
    return out


def plan_hash(plan):
    """Canonical, content-addressed hash of the approved task graph.

    Only identity-bearing fields participate; free text does not. Two plans
    with the same material content produce the same hash regardless of dict
    ordering, so an approval stays valid across serialization round-trips and
    is invalidated by any material modification.
    """
    if isinstance(plan, dict) and "tasks" in plan:
        tasks = plan.get("tasks") or []
    else:
        tasks = plan
    canonical = [_canonical(task_hash_fields(t)) for t in tasks]
    payload = {"schema_version": V.PLAN_SCHEMA_VERSION, "tasks": canonical}
    return "planhash-" + hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:24]


def classify_risk(plan, config=None):
    """Risk-aware classification with explicit reasons (spec 10.6-10.7).

    Returns {"level": ..., "reasons": [...], "approval_recommended": bool}.
    The `auto` approval policy uses this evaluation; it never skips the check
    silently — low-risk plans simply do not require an approval record.
    """
    if not isinstance(plan, dict):
        return {"level": "critical", "reasons": ["plan is not an object"],
                "approval_recommended": True}
    tasks = plan.get("tasks") or []
    config = config or {}
    delegation = (config.get("delegation") or {})
    destructive = delegation.get("require_confirmation_for_destructive_actions", True)
    level = "low"
    reasons = []

    def raise_to(new_level, reason):
        nonlocal level
        reasons.append(reason)
        if RISK_LEVELS.index(new_level) > RISK_LEVELS.index(level):
            level = new_level

    declared = plan.get("risk")
    if declared in ("high", "critical"):
        raise_to(declared, "plan declares risk %s" % declared)
    if len(tasks) > 3:
        raise_to("medium", "plan fans out to %d tasks" % len(tasks))
    if any((t.get("mode") == "redundant") for t in tasks):
        raise_to("medium", "plan includes redundant execution")
    if any((t.get("isolation") == "shared") and (t.get("mode") != "single")
           for t in tasks):
        raise_to("high", "plan writes to a shared working directory")
    if destructive:
        reasons.append("destructive operations require explicit per-operation approval")
    return {
        "level": level,
        "reasons": reasons,
        "approval_recommended": level in ("medium", "high", "critical"),
    }


def plan_preview(run_id, plan, config, *, eligibility=None):
    """Build the structured plan preview presented for approval (spec 10.6).

    `eligibility` optionally maps agent id -> descriptor for installed/auth
    status display; unknown agents stay unknown.
    """
    risk = classify_risk(plan, config)
    execution = (config or {}).get("execution") or {}
    tasks_out = []
    for spec in plan.get("tasks") or []:
        agents = spec.get("eligible_agents") or spec.get("agents") or []
        tasks_out.append({
            "id": str(spec.get("id") or spec.get("task_id")),
            "description": spec.get("description"),
            "profile": spec.get("profile"),
            "roles": spec.get("roles") or [],
            "dependencies": [str(d) for d in (spec.get("dependencies") or [])],
            "mode": spec.get("mode", "single"),
            "redundancy_count": spec.get("redundancy_count"),
            "agents": agents,
            "agent_status": {
                a: ((eligibility or {}).get(a) or {})
                for a in agents
            },
            "isolation": spec.get("isolation") or execution.get("isolation", "worktree"),
            "requested_model": spec.get("requested_model"),
            "requested_effort": spec.get("requested_effort"),
            "expected_artifacts": spec.get("expected_artifacts") or [],
            "verification": spec.get("verification") or {},
        })
    preview = {
        "schema_version": V.PLAN_SCHEMA_VERSION,
        "run_id": run_id,
        "plan_hash": plan_hash(plan),
        "task_count": len(tasks_out),
        "tasks": tasks_out,
        "runtime": (config or {}).get("runtime", "auto"),
        "isolation_default": execution.get("isolation", "worktree"),
        "max_parallel": execution.get("max_parallel", 3),
        "limits": {
            "timeout_seconds": execution.get("timeout_seconds", 1800),
            "max_run_seconds": ((config or {}).get("limits") or {}).get("max_run_seconds", 0),
            "max_output_bytes": ((config or {}).get("limits") or {}).get("max_output_bytes", 0),
        },
        "risk_classification": {"level": risk["level"], "reasons": risk["reasons"]},
        "approval": {
            "recommended": risk["approval_recommended"],
            "note": "approval is bound to plan_hash; any material plan modification "
                    "invalidates prior approvals",
        },
        "cost_estimate": "unavailable: no reliable provider usage data in this "
                         "implementation (any figure would be an estimate)",
    }
    return preview
