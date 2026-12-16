"""Unified CLI entry point for the Delegate deterministic execution layer."""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from .adapters import (
    build_headless_argv,
    discover_agents,
    load_adapters,
    probe_cli_version,
    resolve_model_and_effort,
)
from .adjudication import compare_redundant_results, record_adjudication
from .common import (
    ACTIVE_EXEC,
    EXEC_TRANSITIONS,
    Refused,
    RepoPaths,
    SCHEMA_VERSION,
    emit_json,
    log_diag,
    new_id,
    now_iso,
    read_json,
)
from .config import load_config, validate_config
from .prompts import compose_context_packet, compose_prompt
from .report import build_run_report
from .results import collect_execution_result, record_verification, validate_result_file
from .runtimes import HeadlessRuntime, HerdrRuntime, RuntimeContract, RuntimeSelector
from .scheduler import (
    build_execution_plan,
    check_run_budgets,
    count_active_executions,
    has_cycle,
    next_schedulable_tasks,
    reconcile_run,
    refresh_graph,
)
from .security import build_safe_env, check_nested_delegation
from .storage import JsonFileStorageBackend, transition_exec_status, transition_task_status
from .worktree import cleanup_worktree, create_worktree, inspect_repository, integrate_worktree


def _runtimes() -> dict[str, RuntimeContract]:
    return {"headless": HeadlessRuntime(), "herdr": HerdrRuntime()}


def _context() -> tuple[RepoPaths, JsonFileStorageBackend, dict[str, RuntimeContract]]:
    paths = RepoPaths()
    return paths, JsonFileStorageBackend(paths), _runtimes()


def _run_summary(store: JsonFileStorageBackend, run_id: str) -> dict[str, Any]:
    tasks = store.all_tasks(run_id)
    execs = store.all_executions(run_id)
    return {
        "tasks": [
            {
                "task_id": t["task_id"],
                "status": t["status"],
                "verification": t["verification"]["status"],
                "depends": t["depends"],
                "blocked_reason": t.get("blocked_reason") if t["status"] == "blocked" else None,
                "executions": t["executions"],
            }
            for t in tasks.values()
        ],
        "executions": [
            {
                "execution_id": e["execution_id"],
                "task_id": e["task_id"],
                "agent": e["agent_id"],
                "runtime": e["runtime"],
                "status": e["status"],
                "model": e["model"],
                "effort": e["effort"],
                "exit_code": e["exit_code"],
                "started_at": e["started_at"],
                "ended_at": e["ended_at"],
                "worktree": (e.get("worktree") or {}).get("path"),
                "failure_category": e.get("failure_category"),
            }
            for e in execs.values()
        ],
        "ready_tasks": [t["task_id"] for t in tasks.values() if t["status"] == "ready"],
        "active_executions": sum(1 for e in execs.values() if e["status"] in ACTIVE_EXEC),
    }


# ---------------------------------------------------------------- commands
def cmd_validate_config(a: argparse.Namespace) -> None:
    paths, _, _ = _context()
    loaded = load_config(paths)
    adapters = load_adapters()
    errors, warnings = validate_config(
        loaded["config"],
        adapters,
        policy_warnings=loaded["policy_warnings"],
        parse_errors=loaded["parse_errors"],
    )
    emit_json(
        {
            "ok": not errors,
            "config_file": loaded["config_file"],
            "user_config_file": loaded["user_config_file"],
            "using_defaults": loaded["using_defaults"],
            "errors": errors,
            "warnings": warnings,
            "effective_config": loaded["config"],
        },
        0 if not errors else 1,
    )


def cmd_discover_agents(a: argparse.Namespace) -> None:
    paths, _, runtimes = _context()
    loaded = load_config(paths)
    cfg = loaded["config"]
    only = {x.strip() for x in a.only.split(",") if x.strip()} if a.only else None
    agents = discover_agents(cfg, only=only, runtime_filter=a.runtime, probe_auth=not a.no_auth_probe)
    rt_info = {rid: rt.discover(cfg) for rid, rt in runtimes.items()}
    allow = (cfg.get("agents") or {}).get("allow")
    note = (
        "Default discovery active (no agents.allow configured): confirm agent authorization before running."
        if allow is None
        else f"Explicit allowlist active: {allow}."
    )
    emit_json({"agents": agents, "runtimes": rt_info, "note": note})


def cmd_discover_runtimes(a: argparse.Namespace) -> None:
    paths, _, runtimes = _context()
    cfg = load_config(paths)["config"]
    emit_json({"configured_runtime": cfg.get("runtime", "auto"), "runtimes": {k: v.discover(cfg) for k, v in runtimes.items()}})


def cmd_create_run(a: argparse.Namespace) -> None:
    paths, store, _ = _context()
    loaded = load_config(paths)
    cfg = loaded["config"]
    errors, _ = validate_config(cfg, load_adapters(), policy_warnings=loaded["policy_warnings"], parse_errors=loaded["parse_errors"])
    if errors:
        raise Refused("invalid configuration: " + "; ".join(errors))

    nested = check_nested_delegation(cfg, parent_run_id=a.parent)
    rid = new_id("run")
    base = inspect_repository(paths)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_id": rid,
        "created_at": now_iso(),
        "parent_run_id": nested["parent_run_id"],
        "depth": nested["depth"],
        "ancestor_runs": nested["ancestor_runs"],
        "request": a.request,
        "root": str(paths.root),
        "config_snapshot": cfg,
        "baseline": base,
    }
    state = {
        "schema_version": SCHEMA_VERSION,
        "run_id": rid,
        "created_at": manifest["created_at"],
        "parent_run_id": nested["parent_run_id"],
        "depth": nested["depth"],
        "ancestor_runs": nested["ancestor_runs"],
        "request": a.request,
        "status": "active",
        "config_snapshot": cfg,
        "task_graph": {},
        "tasks": [],
        "executions": [],
        "approvals": [],
        "summary": None,
        "completed_at": None,
    }
    rdir = store.create_run(manifest, state)
    with store.lock_run(rid):
        store.emit_event(rid, "run_created", request=a.request, depth=nested["depth"])
    warnings = []
    if base.get("dirty"):
        warnings.append("working tree has uncommitted changes; worktrees branch from HEAD and exclude uncommitted edits")
    emit_json({"run_id": rid, "run_dir": str(rdir), "baseline": base, "warnings": warnings})


def cmd_list_runs(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    runs: list[dict[str, Any]] = []
    for rid in store.list_run_ids():
        try:
            st = store.load_state(rid)
            execs = store.all_executions(rid)
        except Exception:
            continue
        runs.append(
            {
                "run_id": rid,
                "status": st["status"],
                "request": st["request"][:120],
                "created_at": st["created_at"],
                "active_executions": sum(1 for e in execs.values() if e["status"] in ACTIVE_EXEC),
                "orphaned": sum(1 for e in execs.values() if e["status"] == "orphaned"),
            }
        )
    emit_json({"runs": runs, "incomplete": [r for r in runs if r["status"] == "active"]})


def cmd_add_task(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    with store.lock_run(a.run):
        if (store.run_dir(a.run) / "tasks" / f"{a.id}.json").is_file():
            raise Refused(f"task already exists: {a.id}")
        tasks = store.all_tasks(a.run)
        deps = [d.strip() for d in (a.depends or "").split(",") if d.strip()]
        missing = [d for d in deps if d not in tasks]
        if missing:
            raise Refused(f"unknown dependencies: {missing}")

        cfg = store.load_state(a.run)["config_snapshot"]
        from .common import WRITE_PROFILES

        first_prof = a.profile.split(",")[0].strip()
        access = a.access or ("write" if first_prof in WRITE_PROFILES else "read_only")
        isolation = a.isolation or (cfg["execution"]["isolation"] if access == "write" else "shared")
        if access == "write" and isolation == "shared" and not a.allow_shared_write:
            raise Refused(
                "write tasks require worktree isolation by default; shared writes require --allow-shared-write and explicit approval"
            )

        task = {
            "schema_version": SCHEMA_VERSION,
            "task_id": a.id,
            "run_id": a.run,
            "description": a.description,
            "objective": a.objective or a.description,
            "acceptance": a.acceptance or [],
            "profile": a.profile,
            "role": a.role,
            "agents": [x.strip() for x in (a.agents or "").split(",") if x.strip()],
            "depends": deps,
            "isolation": isolation,
            "access": access,
            "mode": a.mode,
            "expected_artifacts": a.expected_artifact or [],
            "verification_strategy": a.verification_strategy or "independent_evidence_required",
            "status": "pending",
            "blocked_reason": None,
            "verification": {"status": "pending", "evidence": []},
            "executions": [],
            "artifacts": [],
            "created_at": now_iso(),
        }
        if not task["acceptance"]:
            log_diag("warning: no acceptance criteria provided; verification should define observable checks")
        tasks[a.id] = task
        if has_cycle(tasks):
            raise Refused("dependency cycle detected")
        store.save_task(a.run, task)
        state = store.load_state(a.run)
        state.setdefault("task_graph", {})[a.id] = deps
        store.save_state(a.run, state)
        store.emit_event(a.run, "task_created", task_id=a.id, depends=deps, mode=a.mode)
        refresh_graph(store, a.run)
        task = store.load_task(a.run, a.id)
    emit_json({"task": task})


def cmd_plan(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    adapters = load_adapters()
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        res = build_execution_plan(
            store, a.run, cfg, adapters, runtimes, mode_override=a.mode, runtime_override=a.runtime
        )
    emit_json(res)


def cmd_schedule(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        reconcile_run(store, a.run, runtimes, cfg)
        sched = next_schedulable_tasks(store, a.run, cfg)
    emit_json(sched)


def cmd_compose_context(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    tids = [x.strip() for x in a.task_ids.split(",") if x.strip()]
    cfg = store.load_state(a.run)["config_snapshot"]
    max_b = int((cfg.get("budgets") or {}).get("max_context_bytes", 32768))
    pkt = compose_context_packet(store, a.run, tids, max_bytes=max_b)
    if a.out:
        Path(a.out).write_text(json.dumps(pkt, indent=2) + "\n", encoding="utf-8")
    emit_json(pkt)


def cmd_compose_prompt(a: argparse.Namespace) -> None:
    paths, store, _ = _context()
    cfg = store.load_state(a.run)["config_snapshot"]
    upstream = [x.strip() for x in (a.upstream or "").split(",") if x.strip()]
    res = compose_prompt(
        store,
        paths,
        cfg,
        a.run,
        a.task,
        context_file=a.context_file,
        upstream_tasks=upstream or None,
        constraints=a.constraint,
        trust_repo=a.trust_repo,
    )
    emit_json(res)


def cmd_execute(a: argparse.Namespace) -> None:
    paths, store, runtimes = _context()
    adapters = load_adapters()
    with store.lock_run(a.run):
        st = store.load_state(a.run)
        if st["status"] != "active":
            raise Refused(f"run {a.run} is {st['status']}, not active")
        cfg = st["config_snapshot"]
        reconcile_run(store, a.run, runtimes, cfg)
        check_run_budgets(store, a.run, cfg)

        t = store.load_task(a.run, a.task)
        tasks = store.all_tasks(a.run)
        can_run_redundant_more = (
            t["mode"] == "redundant"
            and t["status"] in ("running", "completed")
            and t["verification"]["status"] == "pending"
        )
        if t["status"] == "running" and t["mode"] != "redundant":
            live = [e for e in store.all_executions(a.run).values() if e["task_id"] == a.task and e["status"] in ACTIVE_EXEC]
            if live:
                raise Refused(f"duplicate prevention: task {a.task} already has active execution {live[0]['execution_id']}")
            raise Refused(f"task {a.task} is running with no active execution (ambiguous); inspect and use restart-task")
        if t["status"] not in ("ready", "running") and not can_run_redundant_more:
            why = t.get("blocked_reason") if t["status"] == "blocked" else None
            unmet = [
                d
                for d in t["depends"]
                if not (tasks[d]["status"] == "completed" and tasks[d]["verification"]["status"] == "accepted")
            ]
            raise Refused(
                f"task {a.task} is {t['status']}, not runnable"
                + (f" ({why})" if why else "")
                + (f"; unmet dependencies: {unmet}" if unmet else "")
            )
        active_for_task = [e for e in store.all_executions(a.run).values() if e["task_id"] == a.task and e["status"] in ACTIVE_EXEC]
        if active_for_task and t["mode"] != "redundant":
            raise Refused(f"duplicate prevention: task {a.task} already has active execution {active_for_task[0]['execution_id']}")

        ad = adapters.get(a.agent)
        if not ad:
            raise Refused(f"unsupported agent: {a.agent!r}")
        allow = (cfg.get("agents") or {}).get("allow")
        if allow is not None and a.agent not in allow:
            raise Refused(f"agent {a.agent!r} is not authorized (agents.allow={allow})")
        if allow is None and a.agent not in (t.get("agents") or []) and not a.authorized:
            raise Refused(
                f"agent {a.agent!r} is discovered but not authorized: configure agents.allow, set task --agents {a.agent}, or pass --authorized after user confirmation"
            )
        if t["agents"] and a.agent not in t["agents"]:
            raise Refused(f"agent {a.agent!r} is not in task eligible agents {t['agents']}")

        if a.external:
            if a.runtime not in ("herdr", None):
                raise Refused("--external is only valid for herdr runtime registrations")
            rt = runtimes["herdr"]
            fallback = None
            exe, ver = probe_cli_version(ad)
        else:
            rt, fallback = RuntimeSelector.select(cfg, ad, runtimes, requested_runtime=a.runtime)
            exe, ver = probe_cli_version(ad)
            if rt.runtime_id == "headless" and not exe:
                raise Refused(f"executable {ad['executable']!r} for agent {a.agent} is not installed or on PATH")

        model, effort, reason = resolve_model_and_effort(cfg, ad, t["profile"], a.model, a.effort)
        reason = a.selection_reason or reason

        # Global & per-agent concurrency limits
        max_parallel = int(cfg["execution"]["max_parallel"])
        if count_active_executions(store, a.run) >= max_parallel:
            raise Refused(f"global concurrency limit reached ({max_parallel}); wait for an active execution to finish")
        pa_max = (cfg["execution"].get("per_agent_max") or {}).get(a.agent)
        if pa_max and count_active_executions(store, a.run, a.agent) >= int(pa_max):
            raise Refused(f"per-agent concurrency limit reached for {a.agent} ({pa_max})")

        prompt_text = ""
        prompt_path = Path(a.prompt_file) if a.prompt_file else None
        if prompt_path:
            prompt_text = prompt_path.read_text(encoding="utf-8")
        elif not a.external:
            raise Refused("--prompt-file is required (generate with compose-prompt)")

        eid = new_id("exec")
        per_agent_to = (cfg["execution"].get("per_agent_timeout_seconds") or {}).get(a.agent)
        timeout = int(a.timeout or per_agent_to or cfg["execution"]["timeout_seconds"])

        execution: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "execution_id": eid,
            "run_id": a.run,
            "task_id": a.task,
            "agent_id": a.agent,
            "runtime": rt.runtime_id,
            "role": t["role"],
            "profile": t["profile"],
            "status": "created",
            "model": {"requested": model, "effective": None if model else "unknown"},
            "effort": {"requested": effort, "effective": None if effort else "unknown"},
            "selection_reason": reason,
            "adapter_version": ad.get("adapter_version", "1.0"),
            "adapter_verified": bool(ad.get("verified", False)),
            "cli_version": ver,
            "process": {},
            "cwd": str(paths.root),
            "worktree": None,
            "runtime_ref": json.loads(a.runtime_ref) if a.runtime_ref else None,
            "created_at": now_iso(),
            "started_at": None,
            "ended_at": None,
            "duration_seconds": None,
            "timeout_seconds": timeout,
            "exit_code": None,
            "cancel": None,
            "result": None,
            "integration": None,
            "usage": None,
            "failure_category": None,
            "errors": [],
            "warnings": [],
            "fallback": fallback,
        }
        if not ad.get("verified"):
            execution["warnings"].append("adapter flags not verified against installed CLI")

        store.save_execution(a.run, execution)
        store.emit_event(
            a.run,
            "execution_created",
            a.task,
            eid,
            agent=a.agent,
            runtime=rt.runtime_id,
            model=model,
            effort=effort,
            selection_reason=reason,
            fallback=fallback,
        )
        t["executions"].append(eid)
        if t["status"] == "ready":
            transition_task_status(store, a.run, t, "running")
        else:
            store.save_task(a.run, t)

        try:
            if t["isolation"] == "worktree" and t["access"] == "write":
                wt = create_worktree(paths, a.run, eid)
                execution["worktree"] = wt
                execution["cwd"] = wt["path"]
                store.emit_event(a.run, "worktree_created", a.task, eid, **wt)

            if a.external:
                transition_exec_status(store, a.run, execution, "starting", note="external herdr registration")
                transition_exec_status(store, a.run, execution, "submitted", note="external runtime")
                transition_exec_status(store, a.run, execution, "running", started_at=now_iso())
            else:
                rdir = store.run_dir(a.run)
                adir = rdir / "artifacts" / eid
                argv = build_headless_argv(ad, model, effort, t["access"], prompt_text, prompt_path)
                ancestors = list(st.get("ancestor_runs") or [])
                if a.run not in ancestors:
                    ancestors.append(a.run)
                extra_env = {
                    "DELEGATE_RUN_ID": a.run,
                    "DELEGATE_EXECUTION_ID": eid,
                    "DELEGATE_DEPTH": str(int(st.get("depth", 0))),
                    "DELEGATE_ANCESTOR_RUNS": ",".join(ancestors),
                }
                safe_env = build_safe_env(cfg, ad, extra=extra_env)
                transition_exec_status(store, a.run, execution, "starting", note=f"starting via {rt.runtime_id}")
                sub_info = rt.submit(
                    execution,
                    ad,
                    argv,
                    prompt_text,
                    prompt_path,
                    Path(execution["cwd"]),
                    safe_env,
                    adir,
                )
                if sub_info.get("process"):
                    execution["process"] = sub_info["process"]
                if sub_info.get("runtime_ref"):
                    execution["runtime_ref"] = sub_info["runtime_ref"]
                if sub_info.get("submission_uncertain"):
                    execution["warnings"].append("prompt submission returned error/timeout; inspect runtime before retry")
                transition_exec_status(
                    store,
                    a.run,
                    execution,
                    "submitted",
                    note=f"submitted via {sub_info.get('prompt_delivery', rt.runtime_id)}",
                    started_at=now_iso(),
                )
                store.emit_event(a.run, "process_started", a.task, eid, runtime=rt.runtime_id)
                transition_exec_status(store, a.run, execution, "running")
        except Refused as exc:
            execution["errors"].append(str(exc))
            execution["failure_category"] = "startup_failure"
            transition_exec_status(store, a.run, execution, "failed", note=str(exc))
            tt = store.load_task(a.run, a.task)
            if tt["status"] == "running" and not [
                x for x in store.all_executions(a.run).values() if x["task_id"] == a.task and x["status"] in ACTIVE_EXEC
            ]:
                transition_task_status(store, a.run, tt, "failed", reason=str(exc))
            raise
        except Exception as exc:
            execution["errors"].append(f"{type(exc).__name__}: {exc}")
            execution["failure_category"] = "startup_failure"
            transition_exec_status(store, a.run, execution, "failed", note=str(exc))
            tt = store.load_task(a.run, a.task)
            if tt["status"] == "running" and not [
                x for x in store.all_executions(a.run).values() if x["task_id"] == a.task and x["status"] in ACTIVE_EXEC
            ]:
                transition_task_status(store, a.run, tt, "failed", reason=str(exc))
            raise Refused(f"startup failure: {exc}") from exc

    emit_json(
        {
            "execution_id": eid,
            "task_id": a.task,
            "agent": a.agent,
            "runtime": rt.runtime_id,
            "status": "running",
            "external": bool(a.external),
            "model": execution["model"],
            "effort": execution["effort"],
            "cwd": execution["cwd"],
            "worktree": execution["worktree"],
            "runtime_ref": execution["runtime_ref"],
            "timeout_seconds": timeout,
            "fallback": fallback,
            "note": "Execution started; poll `status`. Start does not independently prove task acceptance or completion.",
        }
    )


def cmd_status(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        findings = reconcile_run(store, a.run, runtimes, cfg)
        st = store.load_state(a.run)
    emit_json(
        {
            "run_id": a.run,
            "run_status": st["status"],
            "request": st["request"],
            "reconciliation": findings,
            **_run_summary(store, a.run),
        }
    )


def cmd_read_output(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    e = store.load_execution(a.run, a.execution)
    rt = runtimes.get(e["runtime"])
    if not rt:
        raise Refused(f"unknown runtime {e['runtime']!r}")
    text, truncated = rt.read_output(e, tail_bytes=a.tail_bytes)
    from .security import redact_secrets

    red, _ = redact_secrets(text)
    emit_json({"execution_id": a.execution, "runtime": e["runtime"], "output": red, "truncated": truncated})


def cmd_cancel(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    with store.lock_run(a.run):
        e = store.load_execution(a.run, a.execution)
        if e["status"] not in ACTIVE_EXEC:
            raise Refused(f"execution {a.execution} is {e['status']}, not active")
        cfg = store.load_state(a.run)["config_snapshot"]
        store.emit_event(a.run, "cancellation_requested", e["task_id"], a.execution, reason=a.reason)
        rt = runtimes.get(e["runtime"])
        if not rt:
            raise Refused(f"unknown runtime {e['runtime']!r}")
        res = rt.cancel(e, int(cfg["execution"].get("kill_grace_seconds", 10)), a.reason)
        e["cancel"] = res
        if res.get("terminated") is True:
            transition_exec_status(store, a.run, e, "cancelled", note="terminated")
            outcome = "terminated"
        elif res.get("terminated") is None:
            store.save_execution(a.run, e)
            store.emit_event(a.run, "cancellation_unknown", e["task_id"], a.execution, **res)
            outcome = "unknown"
        else:
            store.save_execution(a.run, e)
            outcome = "termination_initiated"
        reconcile_run(store, a.run, runtimes, cfg)
    emit_json(
        {
            "execution_id": a.execution,
            "cancellation_requested": True,
            "outcome": outcome,
            "details": res,
        }
    )


def cmd_set_exec_status(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        e = store.load_execution(a.run, a.execution)
        if a.status == "running" and e["status"] == "created":
            transition_exec_status(store, a.run, e, "starting")
            transition_exec_status(store, a.run, e, "submitted")
        extra = {"started_at": now_iso()} if a.status == "running" and not e.get("started_at") else {}
        transition_exec_status(store, a.run, e, a.status, note=a.note, **extra)
        reconcile_run(store, a.run, runtimes, cfg)
    emit_json({"execution_id": a.execution, "status": a.status})


def cmd_record_event(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    with store.lock_run(a.run):
        ev = store.emit_event(a.run, a.type, a.task, a.execution, note=a.note)
    emit_json({"recorded": True, "event": ev})


def cmd_collect(a: argparse.Namespace) -> None:
    paths, store, runtimes = _context()
    adapters = load_adapters()
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        reconcile_run(store, a.run, runtimes, cfg)
        e = store.load_execution(a.run, a.execution)
        findings = read_json(a.findings_file) if a.findings_file else None
        out = collect_execution_result(
            store,
            paths,
            a.run,
            a.execution,
            adapters.get(e["agent_id"]),
            cfg,
            summary_override=a.summary,
            findings=findings,
            open_questions=a.open_question,
        )
    emit_json(
        {
            "result": out["result"],
            "result_file": out["result_file"],
            "execution_status": out["execution"]["status"],
            "note": "Result records agent output only; run verify-result with independent evidence before acceptance.",
        }
    )


def cmd_validate_result(a: argparse.Namespace) -> None:
    ok, errs = validate_result_file(a.file)
    emit_json({"valid": ok, "errors": errs}, 0 if ok else 1)


def cmd_verify(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    with store.lock_run(a.run):
        record_verification(
            store,
            a.run,
            a.task,
            ev_type=a.type,
            source=a.source,
            description=a.description,
            passed=True if a.passed else (False if a.failed else None),
            artifact=a.artifact,
            reproducible_command=a.reproducible_command,
            accept=a.accept,
            reject=a.reject,
            override=a.override,
        )
        refresh_graph(store, a.run)
        t = store.load_task(a.run, a.task)
        ready = [x["task_id"] for x in store.all_tasks(a.run).values() if x["status"] == "ready"]
    emit_json({"task_id": a.task, "task_status": t["status"], "verification": t["verification"], "unblocked": ready})


def cmd_integrate(a: argparse.Namespace) -> None:
    paths, store, _ = _context()
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        t = store.load_task(a.run, a.task)
        e = store.load_execution(a.run, a.execution)
        if e["task_id"] != a.task:
            raise Refused(f"execution {a.execution} belongs to task {e['task_id']}, not {a.task}")

        need_confirm = cfg.get("delegation", {}).get("require_confirmation_for_destructive_actions", True)
        if need_confirm and a.strategy != "manual" and not a.dry_run:
            approvals = store.all_approvals(a.run)
            has_app = any(
                ap.get("decision") == "granted" and ap.get("operation") in (f"integrate:{a.task}", f"integrate:{a.execution}", "integrate")
                for ap in approvals
            )
            if not has_app and not a.approved:
                raise Refused(
                    f"integration requires explicit approval (approve --operation integrate:{a.task} --decision granted, or pass --approved)"
                )
            if a.approved:
                rec = {
                    "schema_version": SCHEMA_VERSION,
                    "approval_id": f"app-{uuid.uuid4().hex[:8]}",
                    "run_id": a.run,
                    "operation": f"integrate:{a.task}",
                    "scope": a.execution,
                    "risk_level": "high",
                    "decision": "granted",
                    "approved_by": "user",
                    "recorded_at": now_iso(),
                    "note": a.approved,
                }
                store.save_approval(a.run, rec)
                store.emit_event(a.run, "approval_granted", a.task, a.execution, operation=rec["operation"])

        res = integrate_worktree(paths, e, t, strategy=a.strategy, dry_run=a.dry_run)
        if not a.dry_run:
            e["integration"] = res
            store.save_execution(a.run, e)
            store.emit_event(a.run, "integration_attempted", a.task, a.execution, **res)
        if res["status"] == "conflict":
            t["blocked_reason"] = f"integration_conflict: {', '.join(res['conflicts'])}"
            store.save_task(a.run, t)
            emit_json({"ok": False, "integration": res, "error": "integration conflict detected; manual/adjudicator resolution required"}, 1)
    emit_json({"ok": True, "integration": res})


def cmd_compare_results(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    emit_json(compare_redundant_results(store, a.run, a.task))


def cmd_adjudicate(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    with store.lock_run(a.run):
        res = record_adjudication(
            store,
            a.run,
            a.task,
            decision=a.decision,
            rationale=a.rationale,
            selected_execution_id=a.selected_execution,
            adjudicator_execution_id=a.adjudicator_execution,
        )
    emit_json(res)


def cmd_restart_task(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        reconcile_run(store, a.run, runtimes, cfg)
        t = store.load_task(a.run, a.task)
        execs = store.all_execs(a.run) if hasattr(store, "all_execs") else store.all_executions(a.run)
        active = [x for x in t["executions"] if execs[x]["status"] in ACTIVE_EXEC]
        if active:
            raise Refused(f"task {a.task} has active executions {active}; cancel them first")
        orphans = [x for x in t["executions"] if execs[x]["status"] == "orphaned"]
        if orphans and not a.acknowledge_ambiguous:
            raise Refused(
                f"executions {orphans} are orphaned (outcome unknown); inspect worktrees/artifacts then pass --acknowledge-ambiguous"
            )
        if t["status"] == "running":
            transition_task_status(store, a.run, t, "failed", reason="superseded by restart after ambiguous state")
            t = store.load_task(a.run, a.task)
        transition_task_status(store, a.run, t, "ready", reason=a.reason, explicit_reopen=True)
        t = store.load_task(a.run, a.task)
        t["verification"] = {"status": "pending", "evidence": t["verification"]["evidence"]}
        t["blocked_reason"] = None
        store.save_task(a.run, t)
    emit_json({"task_id": a.task, "status": "ready", "note": "previous attempts preserved; execute assigns a new execution_id"})


def cmd_resume(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    with store.lock_run(a.run):
        if a.abandon:
            st = store.load_state(a.run)
            st["status"] = "abandoned"
            st["completed_at"] = now_iso()
            store.save_state(a.run, st)
            store.emit_event(a.run, "run_abandoned", note=a.reason)
            emit_json({"run_id": a.run, "status": "abandoned", "note": "artifacts and worktrees preserved"})

        cfg = store.load_state(a.run)["config_snapshot"]
        findings = [] if a.inspect_only else reconcile_run(store, a.run, runtimes, cfg)
        execs = store.all_executions(a.run)
        assess: dict[str, Any] = {"can_continue": [], "finished": [], "ambiguous": [], "worktrees": []}
        import subprocess
        from .runtimes.headless import proc_alive

        for e in execs.values():
            if e["status"] in ACTIVE_EXEC:
                alive = e["runtime"] != "headless" or proc_alive(e.get("process") or {}) == "alive"
                assess["can_continue"].append(e["execution_id"] if alive else f"{e['execution_id']} (unverified)")
            elif e["status"] == "orphaned":
                assess["ambiguous"].append(e["execution_id"])
            elif not e.get("result"):
                assess["finished"].append({"execution_id": e["execution_id"], "status": e["status"], "needs": "collect-results"})

            wt = e.get("worktree")
            if wt and Path(wt["path"]).is_dir():
                dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=wt["path"]).stdout.strip())
                assess["worktrees"].append(
                    {"execution_id": e["execution_id"], "path": wt["path"], "branch": wt["branch"], "uncommitted_changes": dirty}
                )
        store.emit_event(a.run, "recovery_assessed", inspect_only=a.inspect_only)
        st = store.load_state(a.run)
    emit_json(
        {
            "run_id": a.run,
            "run_status": st["status"],
            "reconciliation": findings,
            "assessment": assess,
            **_run_summary(store, a.run),
            "next": "Ambiguous executions are never auto-retried; inspect their worktrees then use restart-task --acknowledge-ambiguous.",
        }
    )


def cmd_approve(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    with store.lock_run(a.run):
        rec = {
            "schema_version": SCHEMA_VERSION,
            "approval_id": f"app-{uuid.uuid4().hex[:8]}",
            "run_id": a.run,
            "operation": a.operation,
            "scope": a.scope or "operation",
            "risk_level": a.risk,
            "decision": a.decision,
            "approved_by": "user",
            "recorded_at": now_iso(),
            "note": a.note,
        }
        store.save_approval(a.run, rec)
        store.emit_event(
            a.run,
            "approval_granted" if a.decision == "granted" else "approval_denied",
            operation=a.operation,
            approval_id=rec["approval_id"],
        )
    emit_json(rec)


def cmd_complete_run(a: argparse.Namespace) -> None:
    _, store, runtimes = _context()
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        reconcile_run(store, a.run, runtimes, cfg)
        execs = store.all_executions(a.run)
        if any(e["status"] in ACTIVE_EXEC for e in execs.values()):
            raise Refused("cannot complete run while active executions remain")
        tasks = store.all_tasks(a.run)
        st = store.load_state(a.run)
        has_failed = any(t["status"] in ("failed", "blocked") or t["verification"]["status"] == "rejected" for t in tasks.values())
        st["status"] = "failed" if (has_failed and not any(t["status"] == "completed" for t in tasks.values())) else "completed"
        st["summary"] = a.summary or f"Completed {sum(1 for t in tasks.values() if t['status'] == 'completed')}/{len(tasks)} tasks."
        st["completed_at"] = now_iso()
        store.save_state(a.run, st)
        store.emit_event(a.run, "run_completed", status=st["status"])
    emit_json({"run_id": a.run, "status": st["status"], "summary": st["summary"]})


def cmd_report(a: argparse.Namespace) -> None:
    _, store, _ = _context()
    emit_json(build_run_report(store, a.run))


def cmd_cleanup(a: argparse.Namespace) -> None:
    paths, store, runtimes = _context()
    removed: list[str] = []
    kept: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    runtime_cleanups: list[dict[str, Any]] = []
    with store.lock_run(a.run):
        cfg = store.load_state(a.run)["config_snapshot"]
        reconcile_run(store, a.run, runtimes, cfg)
        rdir = store.run_dir(a.run)
        for e in store.all_executions(a.run).values():
            if e["status"] in ACTIVE_EXEC:
                if e.get("worktree"):
                    kept.append({"execution_id": e["execution_id"], "reason": "execution still active"})
                continue
            rt = runtimes.get(e["runtime"])
            if rt and e["runtime"] == "herdr" and cfg.get("herdr", {}).get("close_created_panes_on_cleanup", True):
                rc = rt.cleanup_runtime_resources(e, approved=a.approved)
                runtime_cleanups.append({"execution_id": e["execution_id"], **rc})
            res = cleanup_worktree(paths, rdir, e, approved=a.approved)
            if res["action"] == "removed":
                removed.append(e["execution_id"])
            elif res["action"] == "kept":
                kept.append({"execution_id": e["execution_id"], "reason": res["reason"]})
            elif res["action"] == "error":
                errors.append({"execution_id": e["execution_id"], "error": res["error"]})
        if a.approved:
            store.emit_event(a.run, "destructive_cleanup_approved", approval=a.approved)
        store.emit_event(a.run, "cleanup_completed", removed=removed, kept=len(kept))
    emit_json({"removed_worktrees": removed, "kept": kept, "runtime_cleanups": runtime_cleanups, "errors": errors})


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="delegate", description="Deterministic execution layer for the Delegate skill")
    sp = ap.add_subparsers(dest="cmd", required=True)

    def add_cmd(name: str, fn: Any, **kw: Any) -> argparse.ArgumentParser:
        p = sp.add_parser(name, **kw)
        p.set_defaults(fn=fn)
        return p

    add_cmd("validate-config", cmd_validate_config, help="Validate .agents/delegate.yaml and user config")
    p = add_cmd("discover-agents", cmd_discover_agents, help="Discover installed, authenticated, and authorized agents")
    p.add_argument("--only", help="Comma-separated agent IDs selected for this request")
    p.add_argument("--runtime", choices=["auto", "headless", "herdr"])
    p.add_argument("--no-auth-probe", action="store_true")

    add_cmd("discover-runtimes", cmd_discover_runtimes, help="Inspect Headless and Herdr runtime availability and gates")

    p = add_cmd("create-run", cmd_create_run, help="Create a new durable orchestration run")
    p.add_argument("--request", required=True)
    p.add_argument("--parent")

    add_cmd("list-runs", cmd_list_runs, help="List runs and incomplete runs")

    p = add_cmd("add-task", cmd_add_task, help="Register a task in the run dependency graph")
    p.add_argument("--run", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--description", required=True)
    p.add_argument("--objective")
    p.add_argument("--profile", required=True)
    p.add_argument("--role", required=True)
    p.add_argument("--depends")
    p.add_argument("--acceptance", action="append")
    p.add_argument("--agents")
    p.add_argument("--isolation", choices=["worktree", "shared"])
    p.add_argument("--access", choices=["write", "read_only"])
    p.add_argument("--mode", choices=["single", "redundant"], default="single")
    p.add_argument("--expected-artifact", action="append")
    p.add_argument("--verification-strategy")
    p.add_argument("--allow-shared-write", action="store_true")

    p = add_cmd("plan", cmd_plan, help="Build structured execution plan preview and risk assessment")
    p.add_argument("--run", required=True)
    p.add_argument("--mode", choices=["auto", "single", "parallel", "redundant"])
    p.add_argument("--runtime", choices=["auto", "headless", "herdr"])

    p = add_cmd("schedule", cmd_schedule, help="Return schedulable tasks and available concurrency slots")
    p.add_argument("--run", required=True)

    p = add_cmd("compose-context", cmd_compose_context, help="Build bounded structured context packet from upstream results")
    p.add_argument("--run", required=True)
    p.add_argument("--task-ids", required=True)
    p.add_argument("--out")

    p = add_cmd("compose-prompt", cmd_compose_prompt, help="Compose layered prompt separating trusted instructions from untrusted context")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--context-file")
    p.add_argument("--upstream", help="Comma-separated upstream task IDs to inject as structured context")
    p.add_argument("--constraint", action="append")
    p.add_argument("--trust-repo", action="store_true")

    p = add_cmd("execute", cmd_execute, help="Execute a ready task through an authorized agent and runtime")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--agent", required=True)
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--selection-reason")
    p.add_argument("--runtime", choices=["auto", "headless", "herdr"])
    p.add_argument("--prompt-file")
    p.add_argument("--timeout", type=int)
    p.add_argument("--external", action="store_true")
    p.add_argument("--runtime-ref")
    p.add_argument("--authorized", action="store_true", help="Confirm user authorization when agents.allow is unset")

    p = add_cmd("status", cmd_status, help="Reconcile real process/runtime state and summarize run")
    p.add_argument("--run", required=True)

    p = add_cmd("read-output", cmd_read_output, help="Read recent redacted output from an execution")
    p.add_argument("--run", required=True)
    p.add_argument("--execution", required=True)
    p.add_argument("--tail-bytes", type=int, default=8192)

    p = add_cmd("cancel", cmd_cancel, help="Cancel an active execution with process identity verification")
    p.add_argument("--run", required=True)
    p.add_argument("--execution", required=True)
    p.add_argument("--reason", default="requested")

    p = add_cmd("set-execution-status", cmd_set_exec_status, help="Record validated execution lifecycle transition")
    p.add_argument("--run", required=True)
    p.add_argument("--execution", required=True)
    p.add_argument("--status", required=True, choices=sorted(EXEC_TRANSITIONS))
    p.add_argument("--note")

    p = add_cmd("record-event", cmd_record_event, help="Append an event to events.jsonl")
    p.add_argument("--run", required=True)
    p.add_argument("--type", required=True)
    p.add_argument("--task")
    p.add_argument("--execution")
    p.add_argument("--note")

    p = add_cmd("collect-results", cmd_collect, help="Collect redacted logs, diffs, and validated Result record")
    p.add_argument("--run", required=True)
    p.add_argument("--execution", required=True)
    p.add_argument("--summary")
    p.add_argument("--findings-file")
    p.add_argument("--open-question", action="append")

    p = add_cmd("validate-result", cmd_validate_result, help="Validate a result JSON file against result.schema.json")
    p.add_argument("file")

    p = add_cmd("verify-result", cmd_verify, help="Record independent evidence and accept/reject a task")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument(
        "--type",
        choices=[
            "test",
            "build",
            "lint",
            "static_analysis",
            "command_output",
            "review",
            "diff_inspection",
            "doc_validation",
            "external_reference",
            "other",
        ],
    )
    p.add_argument(
        "--source",
        choices=["implementing_agent", "independent_tester", "reviewer", "orchestrator", "external_tool", "human"],
        default="orchestrator",
    )
    p.add_argument("--description")
    p.add_argument("--artifact")
    p.add_argument("--reproducible-command")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--passed", action="store_true")
    g.add_argument("--failed", action="store_true")
    p.add_argument("--accept", action="store_true")
    p.add_argument("--reject", action="store_true")
    p.add_argument("--override", action="store_true")

    p = add_cmd("integrate", cmd_integrate, help="Integrate verified worktree via merge, cherry-pick, patch, or manual")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--execution", required=True)
    p.add_argument("--strategy", choices=["merge", "cherry-pick", "patch", "manual"], default="merge")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--approved")

    p = add_cmd("compare-results", cmd_compare_results, help="Compare redundant execution candidates and deduplicate findings")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)

    p = add_cmd("adjudicate", cmd_adjudicate, help="Record evidence-based adjudication decision")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--decision", choices=["selected", "merged", "rejected_all", "needs_human_decision"], required=True)
    p.add_argument("--rationale", required=True)
    p.add_argument("--selected-execution")
    p.add_argument("--adjudicator-execution")

    p = add_cmd("resume", cmd_resume, help="Assess, reconcile, or abandon an incomplete run")
    p.add_argument("--run", required=True)
    p.add_argument("--inspect", dest="inspect_only", action="store_true")
    p.add_argument("--abandon", action="store_true")
    p.add_argument("--reason")

    p = add_cmd("restart-task", cmd_restart_task, help="Reopen a failed/cancelled/ambiguous task for a new execution ID")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--acknowledge-ambiguous", action="store_true")

    p = add_cmd("approve", cmd_approve, help="Record operation-specific approval or denial")
    p.add_argument("--run", required=True)
    p.add_argument("--operation", required=True)
    p.add_argument("--decision", choices=["granted", "denied"], required=True)
    p.add_argument("--scope")
    p.add_argument("--risk", choices=["low", "medium", "high"], default="medium")
    p.add_argument("--note")

    p = add_cmd("complete-run", cmd_complete_run, help="Mark a run completed/failed when all executions are terminal")
    p.add_argument("--run", required=True)
    p.add_argument("--summary")

    p = add_cmd("report", cmd_report, help="Generate consolidated Run report from durable state")
    p.add_argument("--run", required=True)

    p = add_cmd("cleanup", cmd_cleanup, help="Safely remove completed/merged worktrees and delegate-created panes")
    p.add_argument("--run", required=True)
    p.add_argument("--approved")

    return ap


def main(argv: list[str] | None = None) -> None:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.cmd == "verify-result" and args.type:
        if not (args.passed or args.failed):
            ap.error("--type requires --passed or --failed")
        if not args.description:
            ap.error("--type requires --description")
    try:
        args.fn(args)
    except Refused as exc:
        emit_json({"ok": False, "error": str(exc), "details": exc.details}, 1)
    except BrokenPipeError:
        pass
