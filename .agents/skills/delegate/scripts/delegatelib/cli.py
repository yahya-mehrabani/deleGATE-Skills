"""Delegate CLI: command interface over the deterministic execution layer.

Every command emits machine-readable JSON on stdout and diagnostics on
stderr. Commands never read the conversation; all durable state lives under
<repo>/.agents/delegate/state/runs/<run-id>/.
"""

import argparse
import json
import os
import sys
import time

from . import __version__
from . import artifacts as artifacts_lib
from . import config as config_lib
from . import events as events_lib
from . import prompt as prompt_lib
from . import recovery as recovery_lib
from . import report as report_lib
from . import results as results_lib
from . import scheduler as scheduler_lib
from . import verification as verification_lib
from . import worktree as worktree_lib
from .adapters import adapter_registry, all_adapter_ids, get_adapter
from .atomicio import read_json, write_json_atomic, write_text_atomic
from .errors import DelegateError, SecurityError, StateError, UsageError
from .locking import FileLock
from .paths import repo_root_or_error
from .runtimes.headless import process_is_alive, terminate_tree
from .state import Store


def _emit(payload):
    json.dump(payload, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")


def _diag(message):
    sys.stderr.write(f"{message}\n")


def _store(args):
    repo_root = repo_root_or_error(getattr(args, "repo_root", None))
    return Store(repo_root), repo_root


def _load_config(args, repo_root):
    config = config_lib.load(repo_root, path=getattr(args, "config", None))
    return config


# --------------------------------------------------------------------- config
def cmd_validate_config(args):
    repo_root = repo_root_or_error(args.repo_root)
    config = config_lib.load(repo_root, path=args.config)
    installed = _installed_ids()
    warnings = config_lib.validate(config, known_agent_ids=all_adapter_ids(), installed_agent_ids=installed)
    _emit({
        "valid": True,
        "config_file": config.get("_config_file"),
        "user_config_file": config.get("_user_config_file"),
        "effective": {k: v for k, v in config.items() if not k.startswith("_")},
        "warnings": warnings,
    })
    return 0


def _installed_ids():
    installed = []
    for agent_id in all_adapter_ids():
        adapter = get_adapter(agent_id)
        if adapter and adapter.probe().get("installed"):
            installed.append(agent_id)
    return installed


def cmd_discover_agents(args):
    repo_root = repo_root_or_error(args.repo_root)
    config = config_lib.load(repo_root, path=args.config)
    allow = (config.get("agents") or {}).get("allow") or []
    authorized = set(allow) if allow else None
    discovered = []
    for agent_id in all_adapter_ids():
        adapter = get_adapter(agent_id)
        capability = adapter.capability()
        probe = adapter.probe()
        auth = adapter.auth_status()
        discovered.append({
            "agent": agent_id,
            "display_name": capability["display_name"],
            "installed": probe.get("installed", False),
            "executable": probe.get("executable"),
            "cli_version": probe.get("version"),
            "authorized": (authorized is None or agent_id in authorized) if agent_id != "mock" else agent_id in (authorized or []),
            "auth_status": auth["status"],
            "installed_and_authorized": probe.get("installed", False) and (authorized is None or agent_id in authorized),
            "capabilities": capability,
        })
    _emit({"discovered": discovered, "note": "installation does not imply authorization; "
            "mock is a test double and requires explicit authorization"})
    return 0


def cmd_agent_capability(args):
    adapter = get_adapter(args.agent)
    if adapter is None:
        raise UsageError(f"unknown agent {args.agent!r}; known: {all_adapter_ids()}")
    _emit(adapter.capability())
    return 0


def cmd_list_definitions(args):
    repo_root = repo_root_or_error(args.repo_root)
    skill_dir = _skill_dir()
    out = {}
    for kind in ("role", "profile"):
        entries = []
        builtin_dir = os.path.join(skill_dir, f"{kind}s")
        if os.path.isdir(builtin_dir):
            for name in sorted(os.listdir(builtin_dir)):
                if name.endswith(".md"):
                    entries.append({"name": name[:-3], "provenance": "builtin"})
        repo_dir = os.path.join(repo_root, ".agents", "delegate", f"{kind}s")
        if os.path.isdir(repo_dir):
            for name in sorted(os.listdir(repo_dir)):
                if name.endswith(".md"):
                    entries.append({"name": name[:-3], "provenance": "repository",
                                    "trust": "untrusted until reviewed (security.repository_instructions=require_trust)"})
        out[f"{kind}s"] = entries
    _emit(out)
    return 0


def _skill_dir():
    # cli.py lives at <skill>/scripts/delegatelib/cli.py -> skill root is two up from delegatelib
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ----------------------------------------------------------------------- runs
def cmd_create_run(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)

    request = args.request
    if args.request_file:
        with open(args.request_file, "r", encoding="utf-8") as handle:
            request = handle.read()
    if not request:
        raise UsageError("a request is required (--request or --request-file)")

    parent_run_id = args.parent_run
    nesting_depth = 0
    if parent_run_id:
        nesting_cfg = config.get("nesting") or {}
        if not nesting_cfg.get("enabled"):
            raise SecurityError(
                "nested delegation is disabled by default; enable it explicitly in the "
                "user-level config (nesting.enabled: true) with depth/budget controls"
            )
        parent = store.get_manifest(parent_run_id)
        nesting_depth = int(parent.get("nesting_depth") or 0) + 1
        if nesting_depth > int(nesting_cfg.get("max_depth") or 2):
            raise SecurityError(f"maximum delegation depth {nesting_cfg.get('max_depth')} exceeded")
        # Cycle detection: walk the parent chain
        walker, seen = parent_run_id, set()
        while walker:
            if walker in seen:
                raise SecurityError(f"cycle detected in parent chain at {walker}")
            seen.add(walker)
            walker = store.get_manifest(walker).get("parent_run_id")
        active_nested = len([r for r in store.find_incomplete_runs()
                             if r.get("parent_run_id")])
        if active_nested >= int(nesting_cfg.get("max_active_nested_runs") or 3):
            raise SecurityError("maximum active nested runs reached (nesting.max_active_nested_runs)")

    config_snapshot = {k: v for k, v in config.items() if not k.startswith("_")}
    manifest = store.create_run(
        request=request,
        config_snapshot=config_snapshot,
        parent_run_id=parent_run_id,
        nesting_depth=nesting_depth,
        mode=args.mode,
        requested_runtime=args.runtime,
    )
    if args.plan_file:
        _import_plan(store, config, manifest["run_id"], args.plan_file)
    _emit({"run_id": manifest["run_id"], "status": manifest["status"],
           "state_dir": store.run_dir(manifest["run_id"]), "nesting_depth": nesting_depth})
    return 0


def _import_plan(store, config, run_id, plan_file):
    plan = read_json(plan_file)
    for fields in plan.get("tasks", []):
        store.create_task(run_id, fields=fields)
    _diag(f"imported {len(plan.get('tasks', []))} task(s) from {plan_file}")


def cmd_add_task(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    verification = None
    if args.verification_cmd:
        commands = []
        for spec in args.verification_cmd:
            if "=" in spec:
                name, command = spec.split("=", 1)
                commands.append({"name": name.strip(), "command": command.strip()})
            else:
                commands.append({"name": os.path.basename(spec), "command": spec})
        verification = {"commands": commands, "required": not args.verification_optional}
    fields = {
        "title": args.title,
        "description": args.description,
        "objective": args.objective,
        "acceptance_criteria": args.criteria or [],
        "profiles": args.profile or [],
        "roles": args.role or [],
        "eligible_agents": args.agent or [],
        "dependencies": args.depends or [],
        "isolation": args.isolation,
        "modifies_repo": args.modifies_repo,
        "expected_artifacts": args.expected_artifact or [],
        "verification": verification,
        "redundancy": {"count": args.redundancy, "distinct_agents": True} if args.redundancy else None,
        "delegation_mode": args.mode,
        "requested_model": args.model,
        "requested_effort": args.effort,
        "timeout_seconds": args.timeout_seconds,
    }
    task = store.create_task(args.run, fields=fields)
    _emit({"task_id": task["task_id"], "status": task["status"], "run_id": args.run})
    return 0


def cmd_plan(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    tasks = store.list_tasks(args.run)
    scheduler_lib.validate_graph(tasks)
    ph = scheduler_lib.plan_hash(tasks)
    risk = _risk_classification(tasks, config)
    plan = {
        "run_id": args.run,
        "plan_hash": ph,
        "task_count": len(tasks),
        "tasks": [{
            "task_id": t["task_id"], "title": t.get("title"),
            "profiles": t.get("profiles"), "roles": t.get("roles"),
            "eligible_agents": t.get("eligible_agents"), "dependencies": t.get("dependencies"),
            "isolation": t.get("isolation") or (("worktree" if t.get("modifies_repo") else "shared")),
            "redundancy": t.get("redundancy"),
            "delegation_mode": t.get("delegation_mode") or (config.get("delegation") or {}).get("default_mode"),
            "requested_model": t.get("requested_model"), "requested_effort": t.get("requested_effort"),
        } for t in tasks],
        "runtime": config.get("runtime"),
        "isolation_default": (config.get("execution") or {}).get("isolation"),
        "max_parallel": (config.get("execution") or {}).get("max_parallel"),
        "risk_classification": risk,
        "approval_required": (config.get("delegation") or {}).get("require_plan_approval"),
        "cost_estimate": "estimate unavailable: no reliable provider usage data (any figure would be an estimate)",
        "expected_artifacts": sorted({a for t in tasks for a in (t.get("expected_artifacts") or [])}),
        "verification_strategy": sorted({(t.get("verification") or {}).get("required", False) and "commands_required" or "none" for t in tasks}),
    }
    write_json_atomic(os.path.join(store.run_dir(args.run), "plan.json"), plan)
    events_lib.append_event(store.run_dir(args.run), args.run, "plan_generated",
                            {"plan_hash": ph, "risk": risk})
    _emit(plan)
    return 0


def _risk_classification(tasks, config):
    risk = "low"
    reasons = []
    if len(tasks) >= 3:
        risk, _ = "medium", reasons.append("parallel fan-out over 3 tasks")
    if any((t.get("redundancy") or {}).get("count") for t in tasks):
        risk = "medium"
        reasons.append("redundant execution requested")
    if any(t.get("modifies_repo") for t in tasks):
        if risk == "low":
            risk = "medium"
        reasons.append("repository modifications (worktree isolation + integration gate)")
    destructive = (config.get("delegation") or {}).get("require_confirmation_for_destructive_actions", True)
    if destructive:
        reasons.append("destructive operations require explicit approval")
    return {"level": risk, "reasons": reasons}


def cmd_approve(args):
    store, _repo = _store(args)
    plan_hash = args.plan_hash
    if args.operation == "plan" and not plan_hash:
        plan_path = os.path.join(store.run_dir(args.run), "plan.json")
        if os.path.isfile(plan_path):
            plan_hash = read_json(plan_path).get("plan_hash")
        else:
            raise UsageError("no plan exists for this run; run 'delegate plan' first")
    approval = store.record_approval(args.run, operation=args.operation, plan_hash=plan_hash,
                                     approver=args.approver, note=args.note, granted=not args.deny)
    _emit({"approval_id": approval["approval_id"], "operation": approval["operation"],
           "plan_hash": approval["plan_hash"], "granted": approval["granted"]})
    return 0


def cmd_execute(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    manifest = store.get_manifest(args.run)
    if manifest["status"] in ("completed", "failed", "cancelled", "abandoned"):
        raise StateError(f"run {args.run} is already terminal ({manifest['status']}); use resume/restart")
    engine = scheduler_lib.RunEngine(store, config, args.run, log=_diag)
    summary = engine.execute(mode_override=args.mode, max_parallel=args.max_parallel)
    _emit({"run_id": args.run, "summary": summary,
           "note": "task completion reflects agent results; verification is separate (delegate verify)"})
    return 0


def cmd_status(args):
    store, _repo = _store(args)
    manifest = store.get_manifest(args.run)
    state = store.get_state(args.run)
    _emit({"manifest": manifest, "state": state})
    return 0


def cmd_inspect(args):
    store, _repo = _store(args)
    manifest = store.get_manifest(args.run)
    tasks = store.list_tasks(args.run)
    executions = store.list_executions(args.run)
    _emit({
        "manifest": manifest,
        "tasks": tasks,
        "executions": [{k: e.get(k) for k in (
            "execution_id", "task_id", "agent", "runtime", "status", "attempt",
            "requested_model", "requested_effort", "effective_model", "effective_effort",
            "process", "worktree", "cancellation", "recovery")} for e in executions],
        "approvals": store.list_approvals(args.run),
    })
    return 0


def cmd_cancel(args):
    store, _repo = _store(args)
    run_id = args.run
    targets = []
    if args.execution:
        targets = [store.get_execution(run_id, args.execution)]
    elif args.task:
        targets = [e for e in store.list_executions(run_id, args.task)
                   if e["status"] not in ("completed", "failed", "timed_out", "cancelled")]
    else:
        targets = store.active_executions(run_id)
    results = []
    for execution in targets:
        eid = execution["execution_id"]
        events_lib.append_event(store.run_dir(run_id), run_id, "cancellation_requested",
                                {"reason": args.reason}, task_id=execution["task_id"], execution_id=eid)
        # Register the request on the execution record BEFORE terminating so
        # the engine's finalize path can distinguish cancel-on-sight from
        # failure (kills look like crashes to a racing observer).
        store.update_execution(run_id, eid, fields={"cancellation": {
            "requested": True, "accepted": None, "termination_initiated": None,
            "terminated": None, "outcome": "unknown", "reason": args.reason}})
        process = execution.get("process") or {}
        pid = process.get("pid")
        if pid:
            alive, reason = process_is_alive(pid, expected_start=process.get("start_time_probe"),
                                             cwd_hint=process.get("cwd"))
            if alive:
                outcome = terminate_tree(pid, (config_grace(store) or 10))
            else:
                outcome = {"termination_initiated": False, "terminated": None, "outcome": "process already dead", "identity": reason}
        else:
            outcome = {"termination_initiated": False, "terminated": None, "outcome": "no process recorded"}
        accepted = outcome.get("terminated") is True
        execution_state = store.get_execution(run_id, eid)
        new_status = None
        if execution_state["status"] == "running" and accepted:
            new_status = "cancelled"
        fields = {"cancellation": {"requested": True, "accepted": accepted,
                                   "termination_initiated": outcome.get("termination_initiated", False),
                                   "terminated": outcome.get("terminated"),
                                   "outcome": outcome.get("outcome", "unknown"), "reason": args.reason}}
        if new_status:
            store.update_execution(run_id, eid, status=new_status, fields=fields)
            store.update_task(run_id, execution["task_id"], status="cancelled", fields={"blocked_reason": args.reason})
        else:
            store.update_execution(run_id, eid, fields=fields)
        events_lib.append_event(store.run_dir(run_id), run_id, "cancellation_outcome",
                                outcome, task_id=execution["task_id"], execution_id=eid)
        results.append({"execution_id": eid, "cancellation": fields["cancellation"]})
    if not args.task and not args.execution:
        try:
            if store.get_manifest(run_id)["status"] == "running":
                remaining = store.active_executions(run_id)
                if not remaining:
                    store.set_run_status(run_id, "cancelled")
        except Exception:
            pass
    _emit({"cancelled": results})
    return 0


def config_grace(store):
    return 10


def cmd_resume(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    assessment = recovery_lib.reconcile(store, args.run, log=_diag)
    _emit({"run_id": args.run, "assessment": assessment,
           "next": "review ambiguous executions; use restart/cancel explicitly, then 'delegate execute --run' to continue eligible work"})
    return 0


def cmd_restart(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    execution = recovery_lib.restart_execution(store, config, args.run, args.task, agent_id=args.agent)
    engine = scheduler_lib.RunEngine(store, config, args.run, log=_diag)
    if args.execute:
        summary = engine.execute()
        _emit({"new_execution": execution["execution_id"], "summary": summary})
    else:
        _emit({"new_execution": execution["execution_id"],
               "note": "execution created; run 'delegate execute --run' to drive it"})
    return 0


def cmd_abandon(args):
    store, _repo = _store(args)
    manifest = store.get_manifest(args.run)
    if manifest["status"] == "running":
        raise StateError("run still has active work; cancel first (delegate cancel --run) then abandon")
    store.set_run_status(args.run, "abandoned", summary={"abandoned": True})
    _emit({"run_id": args.run, "status": "abandoned",
           "note": "artifacts preserved; nothing deleted"})
    return 0


# ------------------------------------------------------ results & verification
def cmd_collect_results(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    out = []
    for execution in store.list_executions(args.run):
        result = execution.get("result")
        validation = execution.get("result_validation") or {}
        out.append({
            "execution_id": execution["execution_id"],
            "task_id": execution["task_id"],
            "agent": execution["agent"],
            "status": execution["status"],
            "result_status": (result or {}).get("status"),
            "summary": (result or {}).get("summary", "")[:300],
            "result_valid": validation.get("valid"),
            "validation_errors": validation.get("errors", []),
            "requires_human_review": (result or {}).get("requires_human_review"),
        })
    _emit({"results": out,
           "note": "results are agent claims; run 'delegate verify' for independent evidence"})
    return 0


def cmd_verify(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    outcome = verification_lib.run_verification(store, config, args.run, args.task)
    _emit({"run_id": args.run, "task_id": args.task,
           "verification_status": outcome["status"], "results": outcome["results"]})
    return 0 if outcome["status"] == "passed" else 5


def cmd_adjudicate(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    task = store.get_task(args.run, args.task)
    executions = store.list_executions(args.run, args.task)
    comparison = []
    for execution in executions:
        result = execution.get("result") or {}
        comparison.append({
            "execution_id": execution["execution_id"],
            "agent": execution["agent"],
            "status": result.get("status") or execution["status"],
            "summary": (result.get("summary") or "")[:1500],
            "evidence": result.get("evidence", []),
            "verification_status": task.get("verification_status"),
            "result_valid": (execution.get("result_validation") or {}).get("valid"),
            "requires_human_review": result.get("requires_human_review"),
        })
    if not args.winner:
        _emit({
            "task_id": args.task,
            "independent_results": len(comparison),
            "comparison": comparison,
            "agreement": _agreement(comparison),
            "note": "majority vote is NOT an acceptable correctness mechanism; evaluate evidence, "
                    "requirement coverage, reproducibility and contradictions, then record a decision "
                    "with --winner and a rationale",
        })
        return 0
    if args.winner not in [c["execution_id"] for c in comparison]:
        raise UsageError("--winner must be one of the task's execution ids")
    decision = {
        "winner": args.winner,
        "rationale": args.rationale or "",
        "decided_by": args.decided_by or "orchestrator (LLM evaluation)",
        "decided_at": events_lib.now_iso(),
        "compared": comparison,
    }
    store.update_task(args.run, args.task, fields={"adjudication": decision}, event="adjudication_recorded",
                      event_payload={"winner": args.winner})
    _emit({"task_id": args.task, "adjudication": decision})
    return 0


def _agreement(comparison):
    summaries = [c["summary"] for c in comparison if c["summary"]]
    if len(summaries) < 2:
        return {"verdict": "insufficient_independent_results"}
    return {"verdict": "compare_evidence_manually",
            "note": "identical text does not prove correctness; correlated reasoning must be checked"}


# --------------------------------------------------- worktrees & integration
def cmd_integrate(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    task = store.get_task(args.run, args.task)
    if task["status"] != "completed":
        raise StateError(f"task {args.task} is not completed (status: {task['status']})")
    verification = task.get("verification") or {}
    if verification.get("required") and task.get("verification_status") != "passed":
        raise StateError(
            f"task {args.task} requires verification before integration "
            f"(verification_status={task.get('verification_status')}); run 'delegate verify' first"
        )
    destructive_required = (config.get("delegation") or {}).get(
        "require_confirmation_for_destructive_actions", True)
    if destructive_required and strategy_is_destructive(args.strategy):
        approval = store.has_approval(args.run, f"destructive:integrate:{args.task}")
        if not approval:
            raise SecurityError(
                f"integration with strategy '{args.strategy}' modifies the user's working tree; "
                f"record explicit approval first: delegate approve --run {args.run} "
                f"--operation destructive:integrate:{args.task} --note '<user confirmation>'"
            )
    execution = _task_execution_with_worktree(store, args.run, args.task)
    if not execution:
        raise UsageError(f"task {args.task} has no worktree-isolated execution")
    record = execution["worktree"]
    outcome = worktree_lib.integrate(store, config, args.run, args.task,
                                     strategy=args.strategy, force=args.force, worktree_record=record)
    store.update_task(args.run, args.task, fields={"integration": outcome})
    return _emit({"task_id": args.task, "integration": outcome}) or 0


def strategy_is_destructive(strategy):
    return strategy in ("merge", "cherry-pick", "patch")


def _task_execution_with_worktree(store, run_id, task_id):
    for execution in store.list_executions(run_id, task_id):
        if execution.get("worktree") and execution["worktree"].get("path"):
            return execution
    return None


def cmd_cleanup(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    outcomes = []
    for execution in store.list_executions(args.run):
        record = execution.get("worktree")
        if not record or not record.get("path"):
            continue
        if args.action == "status":
            outcomes.append({"task_id": execution["task_id"], "worktree": record})
            continue
        if args.action == "cleanup":
            approval = store.has_approval(args.run, f"destructive:cleanup:{execution['task_id']}") if \
                (config.get("delegation") or {}).get("require_confirmation_for_destructive_actions", True) else None
            if (config.get("delegation") or {}).get("require_confirmation_for_destructive_actions", True) and not approval and not args.approved:
                outcomes.append({"task_id": execution["task_id"], "skipped": "requires approval "
                                 "(delegate approve --operation destructive:cleanup:%s)" % execution["task_id"]})
                continue
            outcome = worktree_lib.cleanup_worktree(store, args.run, execution["task_id"], record, force=args.force)
            outcomes.append({"task_id": execution["task_id"], **outcome})
            events_lib.append_event(store.run_dir(args.run), args.run, "cleanup_completed",
                                    {"task_id": execution["task_id"]}, task_id=execution["task_id"])
    _emit({"action": args.action, "outcomes": outcomes})
    return 0


def cmd_worktree_diff(args):
    store, repo_root = _store(args)
    config = _load_config(args, repo_root)
    execution = _task_execution_with_worktree(store, args.run, args.task)
    if not execution:
        raise UsageError(f"task {args.task} has no worktree execution")
    artifact, diff, status = worktree_lib.collect_diff(
        store, config, args.run, args.task, execution["execution_id"], execution["worktree"])
    _emit({"task_id": args.task, "patch_artifact": artifact, "status_porcelain": status})
    return 0


# ------------------------------------------------------------------- reporting
def cmd_report(args):
    store, _repo = _store(args)
    report = report_lib.build_report(store, args.run)
    markdown = report_lib.render_markdown(report)
    if args.out:
        write_text_atomic(args.out, markdown)
        _diag(f"markdown report written to {args.out}")
    if args.format == "markdown":
        sys.stdout.write(markdown + "\n")
    else:
        _emit(report)
    return 0


def cmd_events(args):
    store, _repo = _store(args)
    events = store.events(args.run, event_type=args.type, task_id=args.task, execution_id=args.execution)
    _emit({"events": events, "count": len(events)})
    return 0


def cmd_artifacts(args):
    store, _repo = _store(args)
    run_dir = store.require_run_dir(args.run)
    _emit({"artifacts": artifacts_lib.list_artifacts(run_dir, task_id=args.task)})
    return 0


def cmd_version(args):
    _emit({"delegate": __version__, "spec": "TEHC.V2/Delegate architecture 2.0"})
    return 0


# --------------------------------------------------------------------- parser
def build_parser():
    parser = argparse.ArgumentParser(prog="delegate", description=__doc__)
    parser.add_argument("--repo-root", default=None, help="target repository root (default: git discovery)")
    parser.add_argument("--config", default=None, help="explicit config path")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, func, help_text):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=func)
        return p

    add("validate-config", cmd_validate_config, "load, merge and validate configuration")
    add("discover-agents", cmd_discover_agents, "discover installed agents and authorization state")
    p = add("agent-capability", cmd_agent_capability, "capability descriptor for one agent")
    p.add_argument("--agent", required=True)
    add("list-definitions", cmd_list_definitions, "list built-in and user-defined roles/profiles")

    p = add("create-run", cmd_create_run, "create a run")
    p.add_argument("--request", default=None)
    p.add_argument("--request-file", default=None)
    p.add_argument("--mode", default=None, choices=["auto", "single", "parallel", "redundant"])
    p.add_argument("--runtime", default=None, choices=["auto", "headless", "herdr"])
    p.add_argument("--parent-run", default=None, help="parent run id (nested delegation; disabled by default)")
    p.add_argument("--plan-file", default=None, help="import tasks from a plan JSON file")

    p = add("add-task", cmd_add_task, "add a task to a run")
    p.add_argument("--run", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--description", default="")
    p.add_argument("--objective", default=None)
    p.add_argument("--criteria", action="append", help="acceptance criterion (repeatable)")
    p.add_argument("--profile", action="append")
    p.add_argument("--role", action="append")
    p.add_argument("--agent", action="append", help="eligible agent (repeatable)")
    p.add_argument("--depends", action="append", metavar="TASK_ID")
    p.add_argument("--isolation", choices=["worktree", "shared"], default=None)
    p.add_argument("--modifies-repo", action="store_true")
    p.add_argument("--expected-artifact", action="append")
    p.add_argument("--verification-cmd", action="append", metavar="[NAME=]COMMAND")
    p.add_argument("--verification-optional", action="store_true")
    p.add_argument("--redundancy", type=int, default=None, help="number of independent executions")
    p.add_argument("--mode", dest="mode", default=None, choices=["single", "parallel", "redundant", "auto"])
    p.add_argument("--model", default=None)
    p.add_argument("--effort", default=None)
    p.add_argument("--timeout-seconds", type=int, default=None)

    p = add("plan", cmd_plan, "build plan preview + plan hash")
    p.add_argument("--run", required=True)

    p = add("approve", cmd_approve, "record an approval for an operation")
    p.add_argument("--run", required=True)
    p.add_argument("--operation", required=True, help="e.g. plan, destructive:integrate:<task>")
    p.add_argument("--plan-hash", default=None)
    p.add_argument("--approver", default=None)
    p.add_argument("--note", default=None)
    p.add_argument("--deny", action="store_true")

    p = add("execute", cmd_execute, "drive scheduling + execution loop for a run")
    p.add_argument("--run", required=True)
    p.add_argument("--mode", default=None, choices=["auto", "single", "parallel", "redundant"])
    p.add_argument("--max-parallel", type=int, default=None)
    p.add_argument("--timeout", type=int, default=None, help="overall loop seconds (advisory)")

    p = add("status", cmd_status, "run status summary")
    p.add_argument("--run", required=True)
    p = add("inspect", cmd_inspect, "full run inspection")
    p.add_argument("--run", required=True)
    p = add("resume", cmd_resume, "reconcile an interrupted run")
    p.add_argument("--run", required=True)

    p = add("restart", cmd_restart, "new attempt for a task (new execution id)")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--agent", default=None)
    p.add_argument("--execute", action="store_true")

    p = add("cancel", cmd_cancel, "cancel active executions")
    p.add_argument("--run", required=True)
    p.add_argument("--task", default=None)
    p.add_argument("--execution", default=None)
    p.add_argument("--reason", default="cancelled by user")

    p = add("abandon", cmd_abandon, "mark run abandoned (preserves artifacts)")
    p.add_argument("--run", required=True)

    p = add("collect-results", cmd_collect_results, "validate + list all execution results")
    p.add_argument("--run", required=True)

    p = add("verify", cmd_verify, "run independent verification for a task")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)

    p = add("adjudicate", cmd_adjudicate, "compare redundant results / record decision")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--winner", default=None, help="execution id chosen after evidence evaluation")
    p.add_argument("--rationale", default="")
    p.add_argument("--decided-by", default=None)

    p = add("integrate", cmd_integrate, "integrate an accepted task into its base branch")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--strategy", default="merge", choices=["merge", "cherry-pick", "patch", "manual"])
    p.add_argument("--force", action="store_true")

    p = add("cleanup", cmd_cleanup, "worktree cleanup / status for a run")
    p.add_argument("--run", required=True)
    p.add_argument("--action", default="status", choices=["status", "cleanup"])
    p.add_argument("--force", action="store_true")
    p.add_argument("--approved", action="store_true", help="confirmation recorded in conversation")

    p = add("worktree", cmd_worktree_diff, "collect diff for a task's worktree")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)

    p = add("report", cmd_report, "final run report (json|markdown)")
    p.add_argument("--run", required=True)
    p.add_argument("--format", default="json", choices=["json", "markdown"])
    p.add_argument("--out", default=None)

    p = add("events", cmd_events, "run event log")
    p.add_argument("--run", required=True)
    p.add_argument("--type", default=None)
    p.add_argument("--task", default=None)
    p.add_argument("--execution", default=None)

    p = add("artifacts", cmd_artifacts, "list artifacts")
    p.add_argument("--run", required=True)
    p.add_argument("--task", default=None)

    add("version", cmd_version, "print version")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args) or 0
    except DelegateError as exc:
        _diag(f"ERROR: {exc.message}")
        if exc.details:
            _diag(json.dumps(exc.details, indent=2))
        return exc.exit_code
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        _diag("interrupted")
        return 130
    except Exception as exc:  # unexpected
        import traceback

        _diag(f"UNEXPECTED FAILURE: {exc}")
        traceback.print_exc(file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
