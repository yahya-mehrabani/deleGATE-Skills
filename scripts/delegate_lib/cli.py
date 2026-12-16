"""Command interface. stdout carries one JSON document; diagnostics go to stderr.

Exit codes: 0 success, 1 operation failed, 2 invalid input, 3 user approval required.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import SCHEMA_VERSION, __version__, actions, adapters, config as configuration, definitions
from . import procs, scheduler, schema, supervisor
from .runtimes import RUNTIMES
from .security import build_env
from .store import Store
from .util import DelegateError, check_id, delegate_home, read_json, write_json


def discover(loaded: dict) -> list:
    cfg = loaded["config"]
    allow, restrict = cfg["agents"]["allow"], cfg["agents"]["restrict"]
    records = []
    for agent_id in adapters.ADAPTERS:
        adapter = adapters.get(agent_id, cfg["agents"]["config"].get(agent_id, {}))
        env = build_env(cfg, adapter.settings)
        path = adapter.resolve()
        auth = adapter.auth_status(env) if path else None
        authorized = None if allow is None else agent_id in allow
        reasons = []
        if not path:
            reasons.append("not installed or not executable")
        if auth is False:
            reasons.append("not authenticated")
        elif auth is None and path:
            reasons.append("authentication unknown")
        if authorized is None:
            reasons.append("no allowlist: authorize by naming it in the request or approving the plan")
        elif not authorized:
            reasons.append("not in the allowlist")
        if restrict is not None and agent_id not in restrict:
            reasons.append("excluded by the repository")
        runtimes = ["headless"] + (["herdr"] if RUNTIMES["herdr"]().available()[0] else [])
        record = {"id": agent_id, "display_name": adapter.display_name, "adapter_version": adapter.adapter_version,
                  "executable": path, "installed": bool(path), "version": adapter.version(env) if path else None,
                  "authenticated": auth, "runtimes": runtimes, "features": adapter.capabilities(),
                  "effort_mapping": adapter.effort_map, "limitations": adapter.limitations, "authorized": authorized,
                  "eligible": bool(path) and auth is not False and authorized is not False
                  and (restrict is None or agent_id in restrict), "reasons": reasons}
        schema.validate(record, "capability")
        records.append(record)
    return records


def doctor(loaded: dict, store: Store, background: str = None) -> dict:
    """Host compatibility checks. Background survival needs two separate calls."""
    heartbeat = delegate_home() / "selftest.json"
    if background == "start":
        code = ("import time,sys,pathlib\np=pathlib.Path(sys.argv[1])\n"
                "for i in range(120):\n p.with_suffix('.beat').write_text(str(time.time())); time.sleep(1)\n")
        delegate_home().mkdir(parents=True, exist_ok=True)
        child = subprocess.Popen([sys.executable, "-c", code, str(heartbeat)], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        write_json(heartbeat, procs.identity(child.pid))
        return {"started": child.pid, "next": "In a SEPARATE tool call, run `delegate doctor --background check`"}
    if background == "check":
        if not heartbeat.is_file():
            raise DelegateError("no_selftest", "Run `delegate doctor --background start` first", exit_code=2)
        ident = read_json(heartbeat)
        alive = procs.is_alive(ident)
        if alive:
            os.kill(ident["pid"], 15)
        heartbeat.unlink()
        return {"background_processes_survive_between_calls": alive}
    checks = {}

    def check(name, fn):
        try:
            value = fn()
            checks[name] = {"ok": bool(value), "detail": value if isinstance(value, str) else None}
        except Exception as exc:  # a failing check is a result, not a crash
            checks[name] = {"ok": False, "detail": str(exc)}

    check("linux_proc", lambda: Path("/proc/self/stat").exists())
    check("python", lambda: sys.version.split()[0])
    check("git", lambda: shutil.which("git"))
    check("entry_executable", lambda: os.access(scheduler.ENTRY, os.X_OK))
    check("state_writable", lambda: (store.ensure(), str(store.root))[1])
    check("definitions", lambda: f"{len(definitions.load('roles'))} roles, {len(definitions.load('profiles'))} profiles")
    ready, reason = RUNTIMES["herdr"]().available()
    return {"version": __version__, "checks": checks, "herdr": {"available": ready, "reason": reason or None},
            "project_root": str(loaded["root"]), "is_git": loaded["is_git"],
            "all_ok": all(c["ok"] for c in checks.values())}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="delegate", description="Delegate deterministic execution layer")
    parser.add_argument("--cwd", help="project directory (default: current)")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, help_text, run=False, task=False, aliases=()):
        p = sub.add_parser(name, help=help_text, aliases=list(aliases))
        p.set_defaults(name=name)
        if run:
            p.add_argument("run_id")
        if task:
            p.add_argument("task_id")
        return p

    add("validate-config", "check configuration")
    add("config", "show the effective configuration")
    add("discover", "list agents, versions, eligibility", aliases=["discover-agents", "capabilities"])
    p = add("doctor", "host compatibility checks")
    p.add_argument("--background", choices=["start", "check"])
    p = add("trust", "trust this repository's .agents definitions")
    p.add_argument("--note", help="what the user said; without it, only lists the files")
    p = add("plan", "validate a plan and create a run", aliases=["create-run"])
    p.add_argument("plan_file", help="JSON file, or - for stdin")
    p.add_argument("--allow-duplicate", action="store_true")
    p.add_argument("--markdown", action="store_true", help="print only the preview")
    p = add("add-task", "add task(s) to an idle run", run=True)
    p.add_argument("task_file")
    p = add("approve", "record the user's approval of named gates", run=True)
    p.add_argument("--gate", action="append", required=True)
    p.add_argument("--note", required=True, help="what the user actually said")
    p.add_argument("--deny", action="store_true")
    p = add("execute", "start the scheduler", run=True)
    p.add_argument("--foreground", action="store_true")
    p = add("wait", "block until the run stops, needs the user, or times out", run=True)
    p.add_argument("--timeout", type=float, default=540)
    add("status", "current state", run=True)
    add("inspect", "compare recorded state with live processes (read only)", run=True)
    p = add("list-runs", "list runs")
    p.add_argument("--incomplete", action="store_true")
    p = add("results", "normalized results", run=True, aliases=["collect-results"])
    p.add_argument("--task")
    p.add_argument("--group", help="compare the replicas of a redundant task")
    p = add("evidence", "record verification evidence", run=True, task=True)
    p.add_argument("--type", default="review")
    p.add_argument("--description", required=True)
    p.add_argument("--source", default="orchestrator",
                   choices=["implementer", "tester", "reviewer", "researcher", "orchestrator", "external_tool", "user"])
    outcome = p.add_mutually_exclusive_group()
    outcome.add_argument("--passed", dest="passed", action="store_true", default=None)
    outcome.add_argument("--failed", dest="passed", action="store_false")
    p.add_argument("--command-run")
    add("verify", "re-run a task's verification commands", run=True, task=True, aliases=["verify-result"])
    p = add("accept", "accept a completed task", run=True, task=True)
    p.add_argument("--note", required=True)
    p.add_argument("--evidence", help="what you independently checked")
    p.add_argument("--override-invalid", action="store_true")
    p.add_argument("--override-failed", action="store_true")
    p = add("reject", "reject a completed task", run=True, task=True)
    p.add_argument("--note", required=True)
    p = add("integrate", "bring an accepted task's changes into the project", run=True, task=True)
    p.add_argument("--strategy", choices=["patch", "branch"], default="patch")
    p.add_argument("--check", action="store_true")
    p = add("retry", "new attempt for one task", run=True, task=True)
    p.add_argument("--note", required=True)
    p.add_argument("--reconciled", action="store_true")
    p = add("cancel", "request cancellation", run=True)
    p.add_argument("--task")
    add("reconcile", "mark executions whose supervisor died", run=True)
    add("resume", "reconcile and continue eligible tasks", run=True)
    p = add("abandon", "mark a run abandoned; keeps artifacts", run=True)
    p.add_argument("--note", required=True)
    p = add("cleanup", "remove worktrees whose work is preserved", run=True)
    p.add_argument("--discard", action="store_true")
    p = add("report", "final Markdown report", run=True)
    p.add_argument("--markdown", action="store_true")
    add("events", "audit log", run=True)
    return parser


def _read_document(name: str):
    try:
        text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
        return json.loads(text)
    except (OSError, json.JSONDecodeError) as exc:
        raise DelegateError("unreadable_input", f"Cannot read JSON from {name}: {exc}", exit_code=2)


def dispatch(args):
    loaded = configuration.load(args.cwd, strict=args.name != "validate-config")
    store = Store.for_repo(loaded["root"])
    name = args.name
    run_id = getattr(args, "run_id", None)
    if run_id:
        check_id(run_id, "run")
        if not (store.run_dir(run_id) / "manifest.json").is_file():
            raise DelegateError("unknown_run", f"No run {run_id} under {store.root}", exit_code=2)
    if name == "validate-config":
        if loaded["errors"]:
            raise DelegateError("invalid_config", loaded["errors"][0], details=loaded["errors"], exit_code=2)
        return {"valid": True, "warnings": loaded["warnings"], "user_config": loaded["user_config"],
                "repo_config": loaded["repo_config"], "repo_trusted": loaded["trusted"]}
    if name == "config":
        return {"config": loaded["config"], "warnings": loaded["warnings"]}
    if name == "discover":
        return {"agents": discover(loaded), "allowlist": loaded["config"]["agents"]["allow"]}
    if name == "doctor":
        return doctor(loaded, store, args.background)
    if name == "trust":
        files = [str(p) for p in configuration.repo_definition_files(loaded["root"])]
        if not files:
            raise DelegateError("nothing_to_trust", "This project has no .agents definitions", exit_code=2)
        if not args.note:
            return {"trusted": loaded["trusted"], "files": files,
                    "next": "Show these to the user; after they approve, run `delegate trust --note \"...\"`"}
        configuration.record_trust(loaded["root"])
        return {"trusted": True, "files": files}
    if name == "plan":
        data = actions.create(store, _read_document(args.plan_file), loaded, args.allow_duplicate)
        return data["preview_markdown"] if args.markdown else data
    if name == "add-task":
        return actions.add_task(store, run_id, _read_document(args.task_file), loaded)
    if name == "approve":
        return actions.approve(store, run_id, args.gate, args.note, args.deny)
    if name == "execute":
        return actions.execute(store, run_id, args.foreground)
    if name == "wait":
        return actions.wait(store, run_id, args.timeout)
    if name == "status":
        return actions.status(store, run_id)
    if name == "inspect":
        return actions.inspect(store, run_id)
    if name == "list-runs":
        rows = [{"run_id": r, "status": store.run_state(r)["status"], "request": store.manifest(r)["request"],
                 "created_at": store.manifest(r)["created_at"]} for r in store.list_runs()]
        if args.incomplete:
            rows = [r for r in rows if r["status"] in ("planned", "running", "waiting")]
        return {"runs": rows}
    if name == "results":
        return actions.results(store, run_id, args.task, args.group)
    if name == "evidence":
        return actions.add_evidence(store, run_id, args.task_id, args.type, args.description, args.source,
                                    args.passed, args.command_run)
    if name == "verify":
        return actions.verify(store, run_id, args.task_id)
    if name == "accept":
        return actions.accept(store, run_id, args.task_id, args.note, args.evidence, args.override_invalid,
                              args.override_failed)
    if name == "reject":
        return actions.reject(store, run_id, args.task_id, args.note)
    if name == "integrate":
        return actions.integrate(store, run_id, args.task_id, args.strategy, args.check)
    if name == "retry":
        return actions.retry(store, run_id, args.task_id, args.note, args.reconciled)
    if name == "cancel":
        return actions.cancel(store, run_id, args.task)
    if name == "reconcile":
        return {"reconciled": scheduler.reconcile(store, run_id), **actions.status(store, run_id)}
    if name == "resume":
        return actions.resume(store, run_id)
    if name == "abandon":
        return actions.abandon(store, run_id, args.note)
    if name == "cleanup":
        return actions.cleanup(store, run_id, args.discard)
    if name == "report":
        text = actions.report(store, run_id)
        return text if args.markdown else {"report": text}
    if name == "events":
        return {"events": store.events(run_id)}
    raise DelegateError("unknown_command", name, exit_code=2)


def main(argv: list) -> int:
    # Internal entry points used for the detached scheduler and supervisors.
    if argv[:1] == ["_schedule"]:
        scheduler.schedule(Store(Path(argv[1])), argv[2])
        return 0
    if argv[:1] == ["_supervise"]:
        return supervisor.main(argv[1], argv[2], argv[3])
    args = build_parser().parse_args(argv)
    try:
        data = dispatch(args)
    except DelegateError as exc:
        print(json.dumps({"ok": False, "error": {"code": exc.code, "message": exc.message, "details": exc.details}},
                         indent=2))
        return exc.exit_code
    except Exception as exc:
        import traceback
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({"ok": False, "error": {"code": "internal_error", "message": str(exc)}}))
        return 1
    print(data if isinstance(data, str) else json.dumps({"ok": True, "data": data}, indent=2))
    return 0
