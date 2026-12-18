"""Command-line interface for the delegate deterministic execution layer.

Contract (docs/cli.md):
- Structured JSON on stdout; human diagnostics on stderr.
- Documented exit codes (dgate.errors).
- Never mixes diagnostics into stdout.
"""

import argparse
import json
import os
import sys
import time

from . import config as CONFIG
from . import ids as IDS
from . import state as S
from . import vocabulary as V
from .adapters import base as adapters
from .artifacts import list_artifacts
from .errors import (AuthorizationError, ConflictError, DelegateError,
                     NotFoundError, ValidationError)
from .orchestrator import Orchestrator
from .recovery import RecoveryManager
from .runtimes import base as runtimes
from .runtimes import selection as RTSEL
from .security import build_environment, redact
from .worktree import collect_diff, create as wt_create, inspect as wt_inspect, \
    integrate as wt_integrate, list_worktrees, remove as wt_remove

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def find_repo_root(explicit=None):
    root = explicit or os.environ.get("DELEGATE_REPO_ROOT") or os.getcwd()
    return os.path.abspath(root)


def make_components(repo_root, config_path=None):
    cfg, diagnostics = CONFIG.load_config(repo_root, explicit_path=config_path)
    if cfg is None:
        raise ValidationError(
            "configuration invalid: %s" % "; ".join(diagnostics["errors"]),
            details=diagnostics)
    store = S.StateStore(repo_root)
    orch = Orchestrator(repo_root, cfg, store, SKILL_ROOT)
    return cfg, diagnostics, store, orch


def emit(payload, exit_code=0):
    print(json.dumps(payload, indent=2, default=str))
    return exit_code


def emit_error(exc):
    print(json.dumps(exc.to_dict(), indent=2))
    return exc.exit_code


# ----------------------------------------------------------------- commands --

def cmd_validate_config(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics = CONFIG.load_config(repo_root, args.config)
    return emit({
        "valid": cfg is not None,
        "config": {k: v for k, v in (cfg or {}).items() if not k.startswith("_")},
        "diagnostics": diagnostics,
    }, 0 if cfg is not None else 3)


def cmd_discover_agents(args):
    adapters.build_registry()
    found = adapters.discover_agents(include_unsupported=args.all)
    repo_root = find_repo_root(args.repo_root)
    cfg, _diag, _store, _orch = make_components(repo_root, args.config)
    allow = (cfg.get("agents") or {}).get("allow")
    for d in found:
        # Fail-closed reporting (spec 7.1): authorization comes only from an
        # explicit user-level allowlist; without one, NO agent is authorized
        # by installation alone (per-run authorization is a separate step).
        if d["id"] == "mock":
            d["authorized"] = bool(os.environ.get("DELEGATE_ENABLE_MOCK") == "1")
            d["limitations"] = d["limitations"] + [
                "test fixture: never eligible through default discovery"]
        elif allow is not None:
            d["authorized"] = d["id"] in allow
        else:
            d["authorized"] = False
            d["limitations"] = d.get("limitations", []) + [
                "not authorized: no agents.allow list configured; authorize "
                "explicitly per run (delegate authorize-agent) or configure "
                "agents.allow in user-level configuration"]
    return emit({"agents": found,
                 "note": "installed does not imply authorized; without agents.allow "
                         "every real agent is reported unauthorized (fail closed)",
                 "authorization_source": "agents.allow" if allow else "none (fail closed)"})


def cmd_create_run(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    with open(args.plan_file, "r", encoding="utf-8") as fh:
        plan = json.load(fh)
    request = ""
    if args.request_file:
        with open(args.request_file, "r", encoding="utf-8") as fh:
            request = fh.read()
    run = orch.create_run_from_plan(request, plan, parent_run_id=args.parent_run)
    result = {
        "run_id": run["run_id"],
        "status": run["status"],
        "plan_approval": run.get("plan_approval"),
        "plan_hash": run.get("plan_hash"),
        "requested_agents": run.get("requested_agents"),
        "tasks": [t["task_id"] for t in store.list_tasks(run["run_id"])],
        "config_warnings": diagnostics["warnings"],
    }
    if run.get("plan_approval", {}).get("required"):
        approvals = store.list_approvals(run["run_id"])
        result["pending_approval_ids"] = [a["approval_id"] for a in approvals
                                          if a.get("decision") is None]
    return emit(result)


def cmd_add_task(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    with open(args.task_file, "r", encoding="utf-8") as fh:
        spec = json.load(fh)
    task = S.make_task(
        args.run_id, spec.get("description"), profile=spec.get("profile"),
        roles=spec.get("roles") or [],
        objective=spec.get("objective") or spec.get("description"),
        acceptance_criteria=spec.get("acceptance_criteria") or [],
        dependencies=spec.get("dependencies") or [],
        eligible_agents=spec.get("eligible_agents") or [],
        mode=spec.get("mode", "single"),
        isolation=spec.get("isolation"),
        expected_artifacts=spec.get("expected_artifacts") or [],
        verification=spec.get("verification") or {},
        task_id=spec.get("id") or spec.get("task_id"),
    )
    store.add_task(args.run_id, task)
    return emit({"task_id": task["task_id"], "status": task["status"]})


def cmd_approve(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    approval = orch.approve(args.run_id, args.approval_id, args.decision, args.decided_by)
    return emit({"approval_id": approval["approval_id"], "decision": approval["decision"],
                 "operation": approval["operation"],
                 "plan_hash": approval.get("plan_hash"),
                 "note": "approval is specific to operation %r only; plan approvals "
                         "are bound to the recorded plan hash"
                         % approval["operation"]})


def cmd_authorize_agent(args):
    """Record an explicit per-run agent authorization (spec 7.3)."""
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    agent_ids = [a.strip() for a in args.agents.split(",") if a.strip()]
    approval = orch.authorize_agents(
        args.run_id, agent_ids, args.decided_by,
        decision="denied" if args.deny else "approved",
        reason=args.reason)
    return emit({"approval_id": approval["approval_id"],
                 "operation": "agent_authorization",
                 "agents": agent_ids,
                 "decision": approval["decision"],
                 "note": "authorization is scoped to this run only and never "
                         "mutates user-level configuration"})


def cmd_adjudicate(args):
    """Record a persisted adjudication decision (spec 10.5)."""
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    decision = orch.adjudicate(args.run_id, args.task_id, args.winner_execution,
                               args.rationale, decided_by=args.decided_by)
    return emit({"task_id": decision["task_id"],
                 "winner": decision["winner"],
                 "rationale": decision["rationale"],
                 "decided_by": decision["decided_by"],
                 "decided_at": decision["decided_at"],
                 "compared_independent_results":
                     decision["compared"]["independent_results"],
                 "note": "majority vote alone is not proof of correctness; "
                         "integration requires this accepted record"})


def cmd_execute(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    if args.no_wait:
        result = orch.execute(args.run_id, wait=False)
        return emit(result)
    try:
        result = orch.execute(args.run_id, wait=True, max_seconds=args.max_seconds,
                              poll_interval=args.poll_interval)
    except DelegateError as exc:
        if exc.exit_code == 8:
            summary = orch.run_summary(args.run_id)
            summary["warning"] = exc.message
            return emit(summary, 8)
        raise
    return emit(result)


def cmd_status(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    return emit(store.run_overview(args.run_id))


def cmd_cancel(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    if args.execution_id:
        outcome = orch.cancel_execution(args.run_id, args.execution_id, args.reason)
        return emit({"execution_id": args.execution_id, "cancellation": outcome})
    outcomes = orch.cancel_run(args.run_id, args.reason)
    return emit({"run_id": args.run_id, "status": "cancelled", "cancellations": outcomes})


def cmd_verify_result(args):
    from . import results as RES
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    record = RES.record_verification(
        store, args.run_id, args.execution_id, verdict=args.verdict,
        reviewer=args.reviewer, notes=args.notes)
    return emit(record)


def cmd_collect_results(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    executions = store.list_executions(args.run_id, task_id=args.task_id)
    out = []
    for ex in executions:
        result = store.get_result(args.run_id, ex["execution_id"])
        verification = None
        vpath = os.path.join(store.run_dir(args.run_id), "results",
                             "%s.verification.json" % ex["execution_id"])
        if os.path.isfile(vpath):
            with open(vpath, "r", encoding="utf-8") as fh:
                verification = json.load(fh)
        out.append({"execution": {k: ex.get(k) for k in
                                  ("execution_id", "task_id", "agent_id", "runtime_id",
                                   "status", "role", "profile", "requested_model",
                                   "effective_model", "requested_effort",
                                   "effective_effort", "failure_class")},
                    "result": result, "verification": verification})
    return emit({"run_id": args.run_id, "executions": out})


def cmd_resume(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    rm = RecoveryManager(orch)
    mode = args.mode or "inspect"
    if mode == "inspect":
        if args.run_id:
            return emit(rm.reconcile(args.run_id))
        return emit({"incomplete_runs": [m["run_id"] for m in rm.incomplete_runs()]})
    if not args.run_id:
        raise NotFoundError("--run-id is required for mode %r" % mode)
    if mode == "resume":
        return emit(rm.resume(args.run_id))
    if mode == "restart":
        if not args.task_id:
            raise ValidationError("restart requires --task-id (selective restart only)")
        return emit(rm.restart_task(args.run_id, args.task_id))
    if mode == "cancel":
        return emit(orch.cancel_run(args.run_id, reason="recovery cancel"))
    if mode == "abandon":
        return emit(rm.abandon(args.run_id, reason=args.reason))
    raise ValidationError("unknown recovery mode %r" % mode)


def cmd_compose_prompt(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    task = store.get_task(args.run_id, args.task_id)
    prompt, sections = orch.compose_prompt_for_task(args.run_id, task)
    return emit({"run_id": args.run_id, "task_id": args.task_id,
                 "sections": sections, "prompt": prompt})


def _resolve_worktree(repo_root, run_id, task_id, explicit):
    if explicit:
        return explicit
    if not (run_id and task_id):
        raise ValidationError(
            "--worktree is required unless both --run-id and --task-id are given")
    cfg, _diagnostics, store, _orch = make_components(repo_root, None)
    for ex in store.list_executions(run_id):
        if ex.get("task_id") != task_id:
            continue
        path = (ex.get("worktree") or {}).get("path")
        if path:
            return path if os.path.isabs(path) else os.path.join(repo_root, path)
    raise NotFoundError(
        "no worktree recorded for run %s task %s" % (run_id, task_id),
        details={"run_id": run_id, "task_id": task_id})


def cmd_worktree(args):
    repo_root = find_repo_root(args.repo_root)
    if args.action == "inspect":
        return emit(wt_inspect(repo_root))
    if args.action == "list":
        return emit({"worktrees": list_worktrees(repo_root)})
    if args.action == "create":
        info = wt_create(repo_root, args.run_id, args.task_id, base=args.base)
        return emit(info)
    if args.action == "collect-diff":
        wt = _resolve_worktree(repo_root, args.run_id, args.task_id, args.worktree)
        out = collect_diff(repo_root, wt, args.output,
                           base_commit=args.base_commit)
        return emit(out)
    if args.action == "integrate":
        cfg, diagnostics, store, orch = make_components(repo_root, args.config)
        requires_confirmation = bool(
            (cfg.get("delegation") or {})
            .get("require_confirmation_for_destructive_actions", True))
        if args.strategy in ("merge", "cherry-pick") and requires_confirmation:
            if not args.approval_id:
                raise AuthorizationError(
                    "integration is a destructive operation and requires an approved "
                    "approval record (pass --approval-id)")
            approval = store.get_approval(args.run_id, args.approval_id)
            if approval.get("decision") != "approved" or \
                    approval.get("operation") != "worktree_integration":
                raise AuthorizationError(
                    "approval %s does not authorize integration (operation=%s, decision=%s)"
                    % (args.approval_id, approval.get("operation"), approval.get("decision")))
        wt = _resolve_worktree(repo_root, args.run_id, args.task_id, args.worktree)
        result = wt_integrate(repo_root, wt, args.strategy,
                              approval=args.approval_id,
                              require_confirmation=False,
                              patch_file=args.patch_file)
        store.record_event(
            args.run_id,
            "integration_conflict" if result.get("status") == "integration_conflict"
            else "integration_performed",
            task_id=args.task_id,
            payload={"strategy": result.get("strategy"),
                     "status": result.get("status"),
                     "approval_id": args.approval_id})
        return emit(result)
    if args.action == "remove":
        wt = _resolve_worktree(repo_root, args.run_id, args.task_id, args.worktree)
        result = wt_remove(repo_root, wt, force=args.force)
        return emit(result)
    raise ValidationError("unknown worktree action %r" % args.action)


def _report_sections(store, run_id, tasks, executions):
    """Derived report sections (spec 17.2): task outcomes, runtime assignments,
    integration outcomes, conflicts, and resource usage."""
    completed = [t["task_id"] for t in tasks if t["status"] == "completed"]
    failed_or_blocked = [
        {"task_id": t["task_id"], "status": t["status"],
         "failure_class": t.get("failure_class"),
         "verification_status": t.get("verification_status")}
        for t in tasks if t["status"] in ("failed", "blocked", "cancelled")]
    runtime_assignments = [
        {"execution_id": ex["execution_id"], "task_id": ex["task_id"],
         "runtime_id": ex["runtime_id"],
         "runtime_fallback_from": ex.get("runtime_fallback_from")}
        for ex in executions]
    integration_outcomes, conflicts = [], []
    for event in store.read_events(run_id):
        etype = event.get("event_type")
        if etype == "integration_performed":
            integration_outcomes.append({"task_id": event.get("task_id"),
                                         **(event.get("payload") or {})})
        elif etype == "integration_conflict":
            conflicts.append({"kind": "integration_conflict",
                              "task_id": event.get("task_id"),
                              **(event.get("payload") or {})})
        elif etype == "adjudication_required":
            conflicts.append({"kind": "adjudication_required",
                              "task_id": event.get("task_id")})
    durations = [ex.get("duration_seconds") for ex in executions
                 if isinstance(ex.get("duration_seconds"), int)]
    resource_usage = {
        "executions_total": len(executions),
        "executions_completed": sum(1 for ex in executions
                                    if ex["status"] == "completed"),
        "executions_failed": sum(1 for ex in executions
                                 if ex["status"] in ("failed", "timed_out")),
        "total_duration_seconds": sum(durations),
        "max_execution_duration_seconds": max(durations) if durations else None,
        "artifacts_total": len(list_artifacts(store, run_id)),
        "events_total": len(store.read_events(run_id)),
    }
    return {
        "runtime_assignments": runtime_assignments,
        "completed_tasks": completed,
        "failed_or_blocked_tasks": failed_or_blocked,
        "integration_outcomes": integration_outcomes,
        "conflicts": conflicts,
        "resource_usage": resource_usage,
    }


def cmd_artifact(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    if args.action == "list":
        return emit({"artifacts": list_artifacts(store, args.run_id,
                                                 task_id=args.task_id)})
    if args.action == "collect":
        from . import artifacts as ART
n        meta, dest, warnings = ART.collect(
            store, args.run_id, args.task_id, args.execution_id, args.path,
            args.type, source=args.source, trust=args.trust,
            limits=cfg.get("limits"))
        if args.attach:
            ART.attach(store, args.run_id, args.task_id, args.execution_id, meta)
        store.record_event(args.run_id, "artifact_collected",
                           task_id=args.task_id, execution_id=args.execution_id,
                           payload={"artifact_id": meta["artifact_id"]})
        return emit({"artifact": meta, "absolute_path": dest, "warnings": warnings})
    raise ValidationError("unknown artifact action %r" % args.action)


def cmd_report(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    manifest = store.get_manifest(args.run_id)
    tasks = store.list_tasks(args.run_id)
    executions = store.list_executions(args.run_id)
    results = []
    verifications = []
    for ex in executions:
        r = store.get_result(args.run_id, ex["execution_id"])
        if r:
            results.append(r)
        vpath = os.path.join(store.run_dir(args.run_id), "results",
                             "%s.verification.json" % ex["execution_id"])
        if os.path.isfile(vpath):
            with open(vpath, "r", encoding="utf-8") as fh:
                verifications.append(json.load(fh))
    events = store.read_events(args.run_id)
    report = {
        "schema_version": "1.0",
        "run_id": args.run_id,
        "request": manifest.get("request"),
        "plan": manifest.get("plan"),
        "status": manifest["status"],
        "created_at": manifest.get("created_at"),
        "completed_at": manifest.get("completed_at"),
        "task_graph": [{"task_id": t["task_id"], "dependencies": t.get("dependencies"),
                        "profile": t.get("profile"), "roles": t.get("roles"),
                        "status": t["status"],
                        "verification_status": t.get("verification_status"),
                        "failure_class": t.get("failure_class")} for t in tasks],
        "agent_assignments": [{"execution_id": ex["execution_id"], "task_id": ex["task_id"],
                               "agent_id": ex["agent_id"], "runtime_id": ex["runtime_id"],
                               "role": ex.get("role"),
                               "requested_model": ex.get("requested_model"),
                               "effective_model": ex.get("effective_model"),
                               "requested_effort": ex.get("requested_effort"),
                               "effective_effort": ex.get("effective_effort"),
                               "selection_reason": ex.get("selection_reason"),
                               "adapter_version": ex.get("adapter_version"),
                               "cli_version": ex.get("cli_version"),
                               "status": ex["status"], "exit_code": ex.get("exit_code"),
                               "duration_seconds": ex.get("duration_seconds"),
                               "failure_class": ex.get("failure_class"),
                               "worktree": ex.get("worktree"),
                               "working_dir": ex.get("working_dir")}
                              for ex in executions],
        "results": results,
        "verification": verifications,
        "events_count": len(events),
        "artifacts": list_artifacts(store, args.run_id),
    }
    report.update(_report_sections(store, args.run_id, tasks, executions))
    return emit(report)


def cmd_cleanup(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    manifest = store.get_manifest(args.run_id)
    if manifest["status"] not in V.TERMINAL_RUN_STATES and not args.force:
        raise ConflictError(
            "run %s is not terminal (%s); cancel or abandon it before cleanup "
            "(or pass --force with explicit authorization)" % (args.run_id, manifest["status"]))
    removed = []
    wt_root = os.path.join(repo_root, ".agents", "delegate", "worktrees", args.run_id)
    for execution in store.list_executions(args.run_id):
        wt = (execution.get("worktree") or {}).get("path")
        if wt and os.path.isdir(wt):
            result = wt_remove(repo_root, wt, force=args.force)
            removed.append({"worktree": wt, "removed": result.get("removed", False)})
    if os.path.isdir(wt_root) and not os.listdir(wt_root):
        os.rmdir(wt_root)
    return emit({"run_id": args.run_id, "cleaned": removed,
                 "note": "state directory preserved for audit; delete manually if needed"})


def cmd_env(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    env = build_environment(cfg)
    return emit({"env_keys": sorted(env.keys()),
                 "note": "variables that would be inherited by agent processes"})


def cmd_schema(args):
    schemas_dir = os.path.join(SKILL_ROOT, "schemas")
    path = os.path.join(schemas_dir, "%s.schema.json" % args.name)
    if not os.path.isfile(path):
        raise NotFoundError("schema not found: %s" % args.name)
    with open(path, "r", encoding="utf-8") as fh:
        return emit(json.load(fh))


# ------------------------------------------------------------------ parser ---

def build_parser():
    parser = argparse.ArgumentParser(
        prog="delegate",
        description="Delegate deterministic execution layer. JSON on stdout, "
                    "diagnostics on stderr.")
    parser.add_argument("--repo-root", help="repository root (default: cwd)")
    parser.add_argument("--config", help="explicit config file path")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("validate-config")
    p.set_defaults(func=cmd_validate_config)

    p = sub.add_parser("discover-agents")
    p.add_argument("--all", action="store_true", help="include unsupported agents")
    p.set_defaults(func=cmd_discover_agents)

    p = sub.add_parser("create-run")
    p.add_argument("--plan-file", required=True)
    p.add_argument("--request-file")
    p.add_argument("--parent-run")
    p.set_defaults(func=cmd_create_run)

    p = sub.add_parser("add-task")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-file", required=True)
    p.set_defaults(func=cmd_add_task)

    p = sub.add_parser("approve")
    p.add_argument("--run-id", required=True)
    p.add_argument("--approval-id", required=True)
    p.add_argument("--decision", required=True, choices=["approved", "denied"])
    p.add_argument("--decided-by", default="user")
    p.set_defaults(func=cmd_approve)

    p = sub.add_parser("authorize-agent")
    p.add_argument("--run-id", required=True)
    p.add_argument("--agents", required=True,
                   help="comma-separated agent IDs to authorize for this run")
    p.add_argument("--decided-by", default="user")
    p.add_argument("--deny", action="store_true",
                   help="record an explicit refusal instead of an approval")
    p.add_argument("--reason")
    p.set_defaults(func=cmd_authorize_agent)

    p = sub.add_parser("adjudicate")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id", required=True)
    p.add_argument("--winner-execution", required=True,
                   help="execution ID accepted as the task's result")
    p.add_argument("--rationale", required=True,
                   help="evidence-based reason for the decision")
    p.add_argument("--decided-by", default="orchestrator (LLM evaluation)")
    p.set_defaults(func=cmd_adjudicate)

    p = sub.add_parser("execute")
    p.add_argument("--run-id", required=True)
    p.add_argument("--max-seconds", type=int, default=None)
    p.add_argument("--poll-interval", type=float, default=None)
    p.add_argument("--no-wait", action="store_true")
    p.set_defaults(func=cmd_execute)

    p = sub.add_parser("status")
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("poll")
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_poll)

    p = sub.add_parser("cancel")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execution-id")
    p.add_argument("--reason")
    p.set_defaults(func=cmd_cancel)

    p = sub.add_parser("verify-result")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execution-id", required=True)
    p.add_argument("--verdict", required=True,
                   choices=["passed", "failed", "adjudication_required", "waived",
                            "not_required"])
    p.add_argument("--reviewer", default="orchestrator")
    p.add_argument("--notes")
    p.set_defaults(func=cmd_verify_result)

    p = sub.add_parser("collect-results")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id")
    p.set_defaults(func=cmd_collect_results)

    p = sub.add_parser("resume")
    p.add_argument("--run-id")
    p.add_argument("--mode", default="inspect",
                   choices=["inspect", "resume", "restart", "cancel", "abandon"])
    p.add_argument("--task-id")
    p.add_argument("--reason")
    p.set_defaults(func=cmd_resume)

    p = sub.add_parser("compose-prompt")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id", required=True)
    p.set_defaults(func=cmd_compose_prompt)

    p = sub.add_parser("worktree")
    p.add_argument("action", choices=["inspect", "list", "create", "collect-diff",
                                      "integrate", "remove"])
    p.add_argument("--run-id")
    p.add_argument("--task-id")
    p.add_argument("--worktree")
    p.add_argument("--base")
    p.add_argument("--base-commit")
    p.add_argument("--output")
    p.add_argument("--strategy", choices=["merge", "cherry-pick", "patch", "manual"])
    p.add_argument("--patch-file")
    p.add_argument("--approval-id")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_worktree)

    p = sub.add_parser("artifact")
    p.add_argument("action", choices=["list", "collect"])
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id")
    p.add_argument("--execution-id")
    p.add_argument("--path")
    p.add_argument("--type", dest="type", default="other")
    p.add_argument("--source", default="orchestrator")
    p.add_argument("--trust", default="agent_generated")
    p.add_argument("--attach", action="store_true")
    p.set_defaults(func=cmd_artifact)

    p = sub.add_parser("report")
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("cleanup")
    p.add_argument("--run-id", required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_cleanup)

    p = sub.add_parser("env")
    p.set_defaults(func=cmd_env)

    p = sub.add_parser("schema")
    p.add_argument("name")
    p.set_defaults(func=cmd_schema)

    return parser


def cmd_poll(args):
    repo_root = find_repo_root(args.repo_root)
    cfg, diagnostics, store, orch = make_components(repo_root, args.config)
    before = {ex["execution_id"]: ex["status"] for ex in store.list_executions(args.run_id)}
    orch._poll_pass(args.run_id)
    after = {ex["execution_id"]: ex["status"] for ex in store.list_executions(args.run_id)}
    changed = {k: {"from": before[k], "to": after[k]} for k in after
               if before.get(k) != after[k]}
    return emit({"run_id": args.run_id, "active": [k for k, v in after.items()
                                                   if v in ("starting", "submitted",
                                                            "running", "blocked",
                                                            "unknown", "created")],
                 "changed": changed})


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help(sys.stderr)
        return 2
    try:
        return args.func(args)
    except DelegateError as exc:
        print("error: %s" % exc.message, file=sys.stderr)
        return emit_error(exc)
    except BrokenPipeError:
        return 0
    except Exception as exc:  # noqa: BLE001 - top-level contract
        print("internal error: %s" % exc, file=sys.stderr)
        return emit_error(DelegateError(str(exc), details={"type": type(exc).__name__}))
