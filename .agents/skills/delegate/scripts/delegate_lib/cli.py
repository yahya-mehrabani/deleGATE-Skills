"""Command-line interface for the Delegate deterministic execution layer."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from typing import Any
from . import __version__
from .adapters.registry import discover_agents
from .config import load_config, find_project_root, _read_yaml
from .errors import DelegateError, ConfigurationError, StateError, AuthorizationError
from .orchestrator import build_plan, execute_run, adjudicate_task
from .recovery import RecoveryManager
from .report import build_report
from .runtimes.herdr import HerdrRuntime
from .runtimes.headless import HeadlessRuntime
from .state import JSONStateStore
from .util import utc_now, write_json_file
from .verification import Verifier
from .worktree import WorktreeManager


def _json_default(obj):
    if isinstance(obj, Path): return str(obj)
    raise TypeError(f"Not JSON serializable: {type(obj).__name__}")


def emit(data: Any) -> None:
    print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False, default=_json_default))


def _load_task_file(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = _read_yaml(path)
    if not isinstance(data, dict): raise ConfigurationError("Task file must contain a JSON/YAML object")
    return data


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="delegate", description="Portable local multi-agent orchestration")
    parser.add_argument("--root", type=Path, help="Project root (defaults to current project)")
    parser.add_argument("--config", type=Path, help="Override project configuration path")
    parser.add_argument("--user-config", type=Path, help="Trusted user-level configuration path")
    parser.add_argument("--version", action="version", version=f"delegate {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("validate-config", help="Load and validate effective configuration")
    p = sub.add_parser("discover-agents", help="Discover supported agents, capabilities, and authorization")
    p.add_argument("--agents", action="append", dest="agents", help="Restrict discovery to a canonical agent ID (repeatable)")
    p.add_argument("--trust-repository", action="store_true", help="Trust the repository agent allowlist for this discovery")
    p = sub.add_parser("runtime-info", help="Inspect runtime availability and authorization")
    p.add_argument("--runtime", choices=["auto", "headless", "herdr"], default="auto")

    p = sub.add_parser("create-run", help="Create durable Run state")
    p.add_argument("--request", required=True)
    p.add_argument("--mode", choices=["auto", "single", "parallel", "redundant"])
    p.add_argument("--runtime", choices=["auto", "headless", "herdr"], help="Explicit runtime selection; choosing herdr is an opt-in")
    p.add_argument("--parent-run-id")

    p = sub.add_parser("add-task", help="Add a task from JSON/YAML or command-line fields")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-file", type=Path)
    p.add_argument("--task-id")
    p.add_argument("--description")
    p.add_argument("--objective")
    p.add_argument("--role", action="append", dest="roles")
    p.add_argument("--profile", action="append", dest="profiles")
    p.add_argument("--agent", action="append", dest="agents", help="Canonical agent; may be repeated for independent instances")
    p.add_argument("--depends-on", action="append", dest="dependencies")
    p.add_argument("--acceptance", action="append", dest="acceptance_criteria")
    p.add_argument("--expected-artifact", action="append", dest="expected_artifacts")
    p.add_argument("--verification-command", action="append", dest="verification_commands", help="JSON argv array, e.g. '[\"python\",\"-m\",\"pytest\"]'")
    p.add_argument("--runtime", choices=["auto", "headless", "herdr"])
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--timeout", type=int)
    p.add_argument("--redundant-count", type=int)
    p.add_argument("--isolation", choices=["worktree", "shared"])
    p.add_argument("--modifies-repository", action="store_true", default=None)
    p.add_argument("--read-only", action="store_true")

    p = sub.add_parser("plan", help="Build dependency-aware plan preview")
    p.add_argument("--run-id", required=True)
    p.add_argument("--trust-repository", action="store_true", help="Explicitly trust repository custom role/profile definitions")

    p = sub.add_parser("authorize-agent", help="Authorize one discovered agent for one Run")
    p.add_argument("--run-id", required=True)
    p.add_argument("--agent", choices=["claude", "codex", "opencode", "gemini", "antigravity"], required=True)
    p.add_argument("--actor", default="user")
    p.add_argument("--reason", required=True)

    p = sub.add_parser("approve", help="Record approval for one exact operation")
    p.add_argument("--run-id", required=True)
    p.add_argument("--operation", required=True)
    p.add_argument("--decision", choices=["approved", "denied"], required=True)
    p.add_argument("--actor", default="user")
    p.add_argument("--reason", default="")

    p = sub.add_parser("execute", help="Execute a previously approved plan")
    p.add_argument("--run-id", required=True)
    p.add_argument("--trust-repository", action="store_true")

    p = sub.add_parser("status", help="Show durable Run, Task, and Execution state")
    p.add_argument("--run-id", required=True)
    p = sub.add_parser("inspect", help="Inspect state; optional reconciliation inspects actual process identity")
    p.add_argument("--run-id", required=True)
    p.add_argument("--reconcile", action="store_true")

    p = sub.add_parser("resume", help="Reconcile a Run; optionally execute pending eligible tasks")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--trust-repository", action="store_true")

    p = sub.add_parser("restart-task", help="Explicitly restart one failed/blocked/unaccepted Task after reconciliation")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id", required=True)
    p.add_argument("--reason", required=True)

    p = sub.add_parser("cancel", help="Request cancellation of one Execution or all active Run executions")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execution-id")
    p.add_argument("--actor", default="user")

    p = sub.add_parser("abandon", help="Abandon a Run without deleting state or artifacts")
    p.add_argument("--run-id", required=True)
    p.add_argument("--reason", required=True)

    p = sub.add_parser("adjudicate", help="Persist an evidence-based decision supplied by the Skill/user")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id", required=True)
    p.add_argument("--decision", choices=["accept", "reject", "inconclusive"], required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--execution-id")
    p.add_argument("--adjudicator", default="delegate-skill")

    p = sub.add_parser("accept-task", help="Explicitly accept a completed Task after human review")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--execution-id", help="Required for redundant Tasks; select the exact Execution being accepted")

    p = sub.add_parser("verify-result", help="Run independent local verification for an existing result")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id", required=True)
    p.add_argument("--execution-id", required=True)

    p = sub.add_parser("report", help="Create a consolidated Run report")
    p.add_argument("--run-id", required=True)

    p = sub.add_parser("worktree-inspect", help="Inspect repository baseline and existing user changes")
    p = sub.add_parser("worktree-diff", help="Collect a Worktree diff for an Execution")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execution-id", required=True)
    p = sub.add_parser("worktree-integrate", help="Integrate a verified Worktree (requires exact operation approval)")
    p.add_argument("--run-id", required=True)
    p.add_argument("--task-id", required=True)
    p.add_argument("--execution-id", required=True)
    p.add_argument("--strategy", choices=["merge", "cherry-pick", "patch"], required=True)
    p = sub.add_parser("worktree-cleanup", help="Remove an approved clean Worktree without deleting uncommitted changes")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execution-id", required=True)

    return parser


def _load_context(args):
    root = (args.root or find_project_root()).resolve()
    config, warnings = load_config(root, args.config, args.user_config)
    store = JSONStateStore(root)
    return root, config, warnings, store


def _status_payload(store, run_id):
    run = store.get_run(run_id)
    manifest = store.get_manifest(run_id)
    return {"manifest": manifest, "state": run, "tasks": store.list_tasks(run_id), "executions": store.list_executions(run_id)}


def _add_task_from_args(args) -> dict[str, Any]:
    if args.task_file:
        task = _load_task_file(args.task_file)
        if args.task_id: task["task_id"] = args.task_id
        if args.runtime is not None:
            task["runtime"] = args.runtime
            task["runtime_explicit"] = args.runtime == "herdr"
        return task
    if not args.description or not args.objective:
        raise ConfigurationError("Provide --task-file or both --description and --objective")
    roles = args.roles or ["implementer"]
    profiles = args.profiles or ["implementation"]
    modifies = args.modifies_repository
    if args.read_only: modifies = False
    if modifies is None:
        modifies = any(p in {"implementation", "bug_fix", "refactoring", "documentation"} for p in profiles)
    verification = {"commands": []}
    for value in args.verification_commands or []:
        try: command = json.loads(value)
        except json.JSONDecodeError as exc: raise ConfigurationError(f"Invalid --verification-command JSON argv: {exc}") from exc
        if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
            raise ConfigurationError("--verification-command must be a non-empty JSON string array")
        verification["commands"].append(command)
    task = {
        "task_id": args.task_id, "description": args.description, "objective": args.objective,
        "roles": roles, "profiles": profiles, "agents": args.agents or [],
        "dependencies": args.dependencies or [], "acceptance_criteria": args.acceptance_criteria or [],
        "expected_artifacts": args.expected_artifacts or [], "verification": verification,
        "modifies_repository": bool(modifies),
    }
    for key, value in (("runtime", args.runtime), ("requested_model", args.model), ("requested_effort", args.effort),
                       ("timeout_seconds", args.timeout), ("redundant_count", args.redundant_count), ("isolation", args.isolation)):
        if value is not None: task[key] = value
    if args.runtime is not None:
        task["runtime_explicit"] = args.runtime == "herdr"
    return task


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        root, config, warnings, store = _load_context(args)
        if args.command == "validate-config":
            emit({
                "ok": True,
                "project_root": str(root),
                "schema_version": "1.0",
                "effective_summary": {
                    "runtime": config.get("runtime"),
                    "agent_authorization": "explicit_allowlist" if config.get("agents", {}).get("allow") is not None else "default_discovery_requires_run_authorization",
                    "execution": {key: config.get("execution", {}).get(key) for key in (
                        "max_parallel", "per_agent_parallel", "isolation", "timeout_seconds", "max_run_seconds",
                        "max_output_bytes", "max_artifact_bytes")},
                    "delegation": {key: config.get("delegation", {}).get(key) for key in (
                        "default_mode", "require_plan_approval", "require_confirmation_for_destructive_actions", "redundant_count")},
                    "security": {
                        "environment_policy": config.get("security", {}).get("environment_policy"),
                        "environment_allowlist": config.get("security", {}).get("environment_allowlist", []),
                        "repository_instructions": config.get("security", {}).get("repository_instructions"),
                        "herdr_opt_in": config.get("security", {}).get("herdr_opt_in", False),
                        "untrusted_agent_output": True,
                    },
                    "context": {key: config.get("context", {}).get(key) for key in (
                        "max_summary_chars", "max_transfer_chars", "retain_transcripts")},
                },
                "warnings": warnings,
            })
        elif args.command == "discover-agents":
            emit({"agents": discover_agents(config, args.agents, trust_repository=args.trust_repository), "warnings": warnings,
                  "authorization_policy": "agents.allow restricts use; missing allowlist invokes default discovery without implying use authorization beyond this policy"})
        elif args.command == "runtime-info":
            headless = HeadlessRuntime(config, store).discover()
            herdr = HerdrRuntime(config, store, explicit_selection=(args.runtime == "herdr")).discover()
            emit({"selected_preference": args.runtime, "headless": headless, "herdr": herdr})
        elif args.command == "create-run":
            created = store.create_run(args.request, config, args.parent_run_id)
            mode = args.mode or config.get("delegation", {}).get("default_mode", "auto")
            updates = {"mode": mode}
            if args.runtime is not None:
                updates["runtime_preference"] = args.runtime
                updates["runtime_preference_explicit"] = args.runtime == "herdr"
            state = store.update_run(created["state"]["run_id"], updates)
            emit({"run_id": created["state"]["run_id"], "manifest": created["manifest"], "state": state})
        elif args.command == "add-task":
            task = store.add_task(args.run_id, _add_task_from_args(args))
            emit({"task": task})
        elif args.command == "plan":
            plan = build_plan(store, args.run_id, config, root, args.trust_repository)
            emit({"plan": plan, "approval_instructions": [f"delegate approve --run-id {args.run_id} --operation {json.dumps(op)} --decision approved" for op in plan["required_approvals"]]})
        elif args.command == "authorize-agent":
            record = store.record_approval(args.run_id, f"agent-use:{args.agent}", "approved", args.actor, {"reason": args.reason, "agent": args.agent})
            emit({"authorization": record, "scope": "this Run only"})
        elif args.command == "approve":
            record = store.record_approval(args.run_id, args.operation, args.decision, args.actor, {"reason": args.reason})
            emit({"approval": record})
        elif args.command == "execute":
            output = execute_run(store, args.run_id, config, root, args.trust_repository)
            emit(output)
        elif args.command == "status":
            emit(_status_payload(store, args.run_id))
        elif args.command == "inspect":
            recovery = RecoveryManager(store)
            output = recovery.inspect(args.run_id)
            if args.reconcile: output["reconciliation"] = recovery.reconcile(args.run_id)
            emit(output)
        elif args.command == "resume":
            recovery = RecoveryManager(store)
            reconciliation = recovery.reconcile(args.run_id)
            result = {"reconciliation": reconciliation, "state": _status_payload(store, args.run_id)}
            if args.execute:
                result["execution"] = execute_run(store, args.run_id, config, root, args.trust_repository)
            emit(result)
        elif args.command == "restart-task":
            output = RecoveryManager(store).restart_task(args.run_id, args.task_id, args.reason)
            emit({"task": output, "note": "A new Execution ID will be created on the next approved execution; previous attempts remain preserved."})
        elif args.command == "cancel":
            # StateStore handles both Run-level and Execution-level requests,
            # including executions that have not yet started a process.
            emit(store.request_cancel(args.run_id, args.execution_id, args.actor))
        elif args.command == "abandon":
            output = RecoveryManager(store).abandon(args.run_id, args.reason)
            emit({"state": output, "artifacts_preserved": True})
        elif args.command == "adjudicate":
            emit({"task": adjudicate_task(store, args.run_id, args.task_id, args.decision, args.reason, args.execution_id, args.adjudicator)})
        elif args.command == "accept-task":
            emit({"task": adjudicate_task(store, args.run_id, args.task_id, "accept", args.reason, args.execution_id, adjudicator="human-user")})
        elif args.command == "verify-result":
            task = store.get_task(args.run_id, args.task_id)
            execution = store.get_execution(args.run_id, args.execution_id)
            result_path = store.run_dir(args.run_id) / "results" / f"{args.execution_id}.json"
            if not result_path.is_file(): raise StateError("Execution has no persisted Result to verify")
            worktree = execution.get("worktree") or {}
            cwd = Path(worktree.get("path", root))
            if not cwd.is_dir(): raise StateError("Execution working directory is no longer available")
            verification = Verifier(config, store).verify(args.run_id, task, execution, cwd)
            emit({"verification": verification})
        elif args.command == "report":
            emit({"report": build_report(store, args.run_id), "report_path": str(store.run_dir(args.run_id) / "report.json")})
        elif args.command == "worktree-inspect":
            emit({"repository": WorktreeManager(root, store).inspect()})
        elif args.command == "worktree-diff":
            emit({"diff": WorktreeManager(root, store).collect_diff(args.run_id, args.execution_id)})
        elif args.command == "worktree-integrate":
            emit({"integration": WorktreeManager(root, store).integrate(args.run_id, args.task_id, args.execution_id, args.strategy, store)})
        elif args.command == "worktree-cleanup":
            emit({"cleanup": WorktreeManager(root, store).cleanup(args.run_id, args.execution_id, store)})
        return 0
    except DelegateError as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc), "exit_code": exc.exit_code}), file=sys.stdout)
        print(str(exc), file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print(json.dumps({"ok": False, "error": "KeyboardInterrupt", "message": "CLI interrupted; inspect Run state and reconcile processes before retrying", "exit_code": 130}), file=sys.stdout)
        return 130
    except Exception as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc), "exit_code": 1}), file=sys.stdout)
        print(f"Unexpected Delegate error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
