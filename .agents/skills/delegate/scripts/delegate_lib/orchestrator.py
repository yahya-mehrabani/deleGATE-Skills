"""Dependency-aware planning, scheduling, execution, evaluation, and adjudication."""
from __future__ import annotations
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any
from .adapters.registry import create_adapter, discover_agents
from .artifacts import ArtifactManager
from .config import validate_model_effort
from .errors import (AdapterError, ApprovalRequired, AuthorizationError, ConfigurationError,
                     DuplicateExecution, RuntimeUnavailable, StateError)
from .models import Result, Verification
from .prompts import compose_prompt
from .runtimes.selector import select_runtime
from .security import redact_text, require_operation_approval
from .util import new_id, utc_now, write_json_file
from .verification import Verifier
from .worktree import WorktreeManager

AGENT_PREFERENCE = ["codex", "claude", "opencode", "gemini", "antigravity"]


def _topological_order(tasks: list[dict[str, Any]]) -> list[str]:
    by_id = {task["task_id"]: task for task in tasks}
    for task in tasks:
        missing = set(task.get("dependencies", [])) - set(by_id)
        if missing:
            raise ConfigurationError(f"Task {task['task_id']} references unknown dependencies: {', '.join(sorted(missing))}")
        if task["task_id"] in task.get("dependencies", []):
            raise ConfigurationError(f"Task {task['task_id']} cannot depend on itself")
    temporary: set[str] = set()
    permanent: set[str] = set()
    order: list[str] = []
    def visit(task_id: str):
        if task_id in permanent: return
        if task_id in temporary: raise ConfigurationError("Task dependency graph contains a cycle")
        temporary.add(task_id)
        for dependency in by_id[task_id].get("dependencies", []): visit(dependency)
        temporary.remove(task_id)
        permanent.add(task_id)
        order.append(task_id)
    for task in sorted(by_id): visit(task)
    return order


def _primary_agent(eligible: list[dict[str, Any]]) -> str:
    ids = {x["id"] for x in eligible if x.get("eligible")}
    for candidate in AGENT_PREFERENCE:
        if candidate in ids: return candidate
    if ids: return sorted(ids)[0]
    raise RuntimeUnavailable("No installed, supported, authorized, headless-compatible agent was discovered")


def _select_agent_model_effort(agent_id: str, task: dict[str, Any], config: dict[str, Any]) -> tuple[str | None, str | None, str]:
    """Apply task request > configured Task Profile > agent default precedence."""
    agent_cfg = config.get("agents", {}).get("config", {}).get(agent_id, {})
    profile_cfg = agent_cfg.get("task_profiles", {}) if isinstance(agent_cfg, dict) else {}
    profile_models: set[str] = set()
    profile_efforts: set[str] = set()
    for profile in task.get("profiles", []):
        selected = profile_cfg.get(profile, {}) if isinstance(profile_cfg, dict) else {}
        if isinstance(selected, dict):
            if selected.get("model"):
                profile_models.add(selected["model"])
            if selected.get("effort"):
                profile_efforts.add(selected["effort"])
    if len(profile_models) > 1 or len(profile_efforts) > 1:
        raise ConfigurationError(
            f"Conflicting model/effort selections across Task Profiles for {agent_id}; choose compatible profiles or specify a single explicit selection"
        )
    model = task.get("requested_model") or next(iter(profile_models), None) or agent_cfg.get("model")
    effort = task.get("requested_effort") or next(iter(profile_efforts), None) or agent_cfg.get("effort")
    if task.get("requested_model") or task.get("requested_effort"):
        source = "explicit task request"
    elif profile_models or profile_efforts:
        source = "agent Task Profile configuration"
    elif model or effort:
        source = "agent default configuration"
    else:
        source = "provider default; no model/effort requested"
    return model, effort, source


def _dependency_context(store, run_id: str, task: dict[str, Any]) -> list[dict[str, Any]]:
    """Transfer only accepted structured results and provenance, never transcripts."""
    output: list[dict[str, Any]] = []
    for dependency_id in task.get("dependencies", []):
        parent = store.get_task(run_id, dependency_id)
        if parent.get("status") != "completed" or not parent.get("accepted"):
            raise StateError(f"Task {task['task_id']} dependency {dependency_id} is not completed and accepted")
        adjudication = parent.get("adjudication") or {}
        accepted_ids = list(adjudication.get("accepted_execution_ids") or parent.get("accepted_execution_ids") or [])
        if not accepted_ids and len(parent.get("execution_ids", [])) == 1:
            accepted_ids = list(parent["execution_ids"])
        if not accepted_ids:
            raise StateError(f"Accepted dependency {dependency_id} has no traceable accepted Execution; refusing context transfer")
        for execution_id in accepted_ids:
            execution = store.get_execution(run_id, execution_id)
            if execution.get("task_id") != dependency_id or execution.get("run_id") != run_id:
                raise StateError(f"Accepted dependency Execution {execution_id} has inconsistent Run/Task provenance")
            result_path = store.run_dir(run_id) / "results" / f"{execution_id}.json"
            if not result_path.is_file():
                raise StateError(f"Accepted dependency Execution {execution_id} has no persisted Result")
            result = json.loads(result_path.read_text(encoding="utf-8"))
            if (result.get("run_id"), result.get("task_id"), result.get("execution_id")) != (run_id, dependency_id, execution_id):
                raise StateError(f"Accepted dependency Result {execution_id} has inconsistent Run/Task/Execution provenance")
            verification_path = store.run_dir(run_id) / "verifications" / f"{execution_id}.json"
            verification = json.loads(verification_path.read_text(encoding="utf-8")) if verification_path.is_file() else {"status": "unknown", "evidence": []}
            if verification.get("status") != "unknown" and (verification.get("run_id"), verification.get("task_id"), verification.get("execution_id")) != (run_id, dependency_id, execution_id):
                raise StateError(f"Accepted dependency Verification {execution_id} has inconsistent Run/Task/Execution provenance")
            output.append({
                "parent_task_id": dependency_id,
                "execution_id": execution_id,
                "trust": "untrusted",
                "source": "accepted-dependency-result",
                "summary": result.get("summary", ""),
                "result_status": result.get("status", "unknown"),
                "verification_status": verification.get("status", "unknown"),
                "evidence": verification.get("evidence", []),
                "artifacts": [
                    {key: artifact.get(key) for key in ("artifact_id", "type", "path", "sha256", "source", "trust") if key in artifact}
                    for artifact in result.get("artifacts", [])
                ],
                "warnings": result.get("warnings", []),
                "error": result.get("error"),
                "adjudication_reason": adjudication.get("reason"),
            })
    return output


def _mode_for(run: dict[str, Any], config: dict[str, Any], tasks: list[dict[str, Any]]) -> str:
    mode = run.get("mode") or config.get("delegation", {}).get("default_mode", "auto")
    if mode != "auto": return mode
    if any(t.get("redundant_count") or t.get("redundant") for t in tasks): return "redundant"
    return "parallel" if len(tasks) > 1 else "single"


def build_plan(store, run_id: str, config: dict[str, Any], project_root: Path, trusted_repository: bool = False) -> dict[str, Any]:
    run = store.get_run(run_id)
    tasks = store.list_tasks(run_id)
    if not tasks: raise ConfigurationError("A Run requires at least one Task before planning")
    order = _topological_order(tasks)
    mode = _mode_for(run, config, tasks)
    if mode not in {"single", "parallel", "redundant", "auto"}:
        raise ConfigurationError(f"Invalid orchestration mode: {mode}")
    if mode == "auto": mode = "single" if len(tasks) == 1 else "parallel"
    approvals = {agent_id for agent_id in ["claude", "codex", "opencode", "gemini", "antigravity"] if store.has_approval(run_id, f"agent-use:{agent_id}")}
    discoveries = discover_agents(config, trust_repository=trusted_repository, run_approvals=approvals)
    eligible = [a for a in discoveries if a.get("eligible")]
    worktrees = WorktreeManager(project_root, store)
    repo_info = worktrees.inspect()
    assignments: list[dict[str, Any]] = []
    total_instances = 0
    for task_id in order:
        task = store.get_task(run_id, task_id)
        explicit_agents = task.get("agents")
        if explicit_agents:
            agent_ids = list(explicit_agents)  # duplicates intentionally represent separate instances
        else:
            agent_ids = [_primary_agent(eligible)]
        if mode == "redundant" and len(agent_ids) == 1:
            count = int(task.get("redundant_count") or config.get("delegation", {}).get("redundant_count", 2))
            if count < 2: raise ConfigurationError("Redundant execution requires at least two independent instances")
            agent_ids = agent_ids * count
        elif task.get("redundant_count") and len(agent_ids) == 1:
            agent_ids = agent_ids * int(task["redundant_count"])
        if not agent_ids:
            raise ConfigurationError(f"Task {task_id} has no eligible agent assignment")
        task_assignments = []
        for index, agent_id in enumerate(agent_ids, 1):
            capability = next((item for item in discoveries if item["id"] == agent_id), None)
            if not capability or not capability.get("installed"):
                raise RuntimeUnavailable(f"Requested agent {agent_id!r} is not installed")
            if not capability.get("authorized"):
                raise AuthorizationError(f"Requested agent {agent_id!r} is installed/discovered but not authorized. Use a trusted agents.allow entry or obtain per-Run authorization with `delegate authorize-agent --run-id {run_id} --agent {agent_id}`")
            if not capability.get("supported"):
                raise RuntimeUnavailable(f"Requested agent {agent_id!r} is installed but its headless prompt interface is unknown or unsupported")
            requested_model, requested_effort, model_selection_source = _select_agent_model_effort(agent_id, task, config)
            valid, reasons = validate_model_effort(agent_id, config, requested_model, requested_effort, capability.get("execution", {}))
            if not valid: raise ConfigurationError(f"Model/effort validation failed for {agent_id}: {'; '.join(reasons)}")
            runtime_preference = task.get("runtime") or run.get("runtime_preference") or config.get("runtime", "auto")
            explicit_herdr = bool(task.get("runtime_explicit") or run.get("runtime_preference_explicit") or config.get("_user_runtime_preference") == "herdr")
            runtime, runtime_selection = select_runtime(runtime_preference, config, store, explicit_selection=explicit_herdr)
            runtime_state = runtime.discover()
            if runtime.runtime_id == "herdr" and runtime_state.get("capabilities", {}).get("start") != "supported":
                raise RuntimeUnavailable("Herdr is installed/authorized but its safe execution contract is not established by the local CLI help/official Skill; strict selection fails without fallback")
            modifies = bool(task.get("modifies_repository", False))
            isolation = task.get("isolation") or config.get("execution", {}).get("isolation", "worktree")
            if modifies and isolation == "worktree" and not repo_info["is_git_repository"]:
                raise ConfigurationError(f"Task {task_id} modifies a repository but the project is not a Git repository; select shared isolation explicitly with approval")
            if modifies and isolation not in {"worktree", "shared"}:
                raise ConfigurationError(f"Unsupported isolation for Task {task_id}: {isolation}")
            task_assignments.append({
                "agent": agent_id, "instance": index, "role": task.get("roles", ["implementer"])[0],
                "profile": task.get("profiles", ["implementation"])[0],
                "roles": task.get("roles", ["implementer"]), "profiles": task.get("profiles", ["implementation"]),
                "runtime": runtime.runtime_id, "runtime_selection": runtime_selection, "runtime_explicit": bool(task.get("runtime_explicit") or run.get("runtime_preference_explicit") or config.get("_user_runtime_preference") == "herdr"),
                "requested_model": requested_model or config.get("agents", {}).get("config", {}).get(agent_id, {}).get("model"),
                "requested_effort": requested_effort or config.get("agents", {}).get("config", {}).get(agent_id, {}).get("effort"),
                "effective_model": None, "effective_effort": None,
                "cli_version": capability.get("cli_version"), "adapter_version": capability.get("adapter_version"),
                "permission_profile": capability.get("permission_profile", "unknown"),
                "working_directory": str(project_root), "isolation": isolation,
                "modifies_repository": modifies,
                "selection_reason": f"{model_selection_source}; " + ("explicit task assignment" if explicit_agents else f"default discovery preference selected {agent_id}"),
            })
        total_instances += len(task_assignments)
        assignments.append({"task_id": task_id, "description": task["description"], "dependencies": task.get("dependencies", []),
                            "status": task.get("status"), "acceptance_criteria": task.get("acceptance_criteria", []),
                            "modifies_repository": bool(task.get("modifies_repository", False)),
                            "expected_artifacts": task.get("expected_artifacts", []), "verification": task.get("verification", {}),
                            "assignments": task_assignments})

    risk_reasons = []
    if any(task["modifies_repository"] for task in assignments): risk_reasons.append("repository-modifying execution")
    if mode == "redundant" or any(len(item["assignments"]) > 1 for item in assignments):
        risk_reasons.append("independent redundant execution")
    if total_instances > 3: risk_reasons.append(f"fan-out of {total_instances} execution instances")
    if any(task.get("isolation") == "shared" for item in assignments for task in item["assignments"]): risk_reasons.append("shared working-directory modification")
    risk = "high" if risk_reasons else ("medium" if mode == "parallel" else "low")
    approval_policy = config.get("delegation", {}).get("require_plan_approval", "auto")
    approval_required = approval_policy == "always" or (approval_policy == "auto" and risk == "high")
    required_approvals = [f"execute:{run_id}"] if approval_required else []
    for item in assignments:
        if item["modifies_repository"] and item["assignments"][0]["isolation"] == "shared":
            required_approvals.append(f"shared-write:{run_id}:{item['task_id']}")
    plan = {
        "schema_version": "1.0", "plan_id": new_id("plan"), "run_id": run_id,
        "created_at": utc_now(), "mode": mode, "tasks_in_order": order,
        "tasks": assignments, "max_parallel": 1 if mode == "single" else int(config.get("execution", {}).get("max_parallel", 3)),
        "per_agent_parallel": config.get("execution", {}).get("per_agent_parallel", {}),
        "isolation_default": config.get("execution", {}).get("isolation", "worktree"),
        "risk": risk, "risk_reasons": risk_reasons,
        "required_approvals": required_approvals,
        "verification_strategy": "Independent local commands per task when configured; otherwise results remain unaccepted pending human or independent-agent evaluation",
        "resource_estimates": {"concurrency": 1 if mode == "single" else int(config.get("execution", {}).get("max_parallel", 3)), "cost": "unknown; no provider pricing/usage source available"},
        "repository": repo_info,
        "limitations": ["Git Worktree is not a security sandbox", "Actual model selection/effective values remain unknown unless provider reports them", "No real agent CLI was found in the current build environment"] if not any(a.get("installed") for a in discoveries) else [],
    }
    write_json_file(store.run_dir(run_id) / "plan.json", plan)
    store.update_run(run_id, {"plan_id": plan["plan_id"], "mode": mode, "required_approvals": required_approvals}, status="planned")
    for item in assignments:
        task = store.get_task(run_id, item["task_id"])
        if task["status"] == "pending" and not task.get("dependencies"):
            store.update_task(run_id, item["task_id"], {"plan_assignment": item["assignments"]}, status="ready")
        else:
            store.update_task(run_id, item["task_id"], {"plan_assignment": item["assignments"]})
    store.append_event(run_id, "run.plan_created", {"plan_id": plan["plan_id"], "mode": mode, "risk": risk, "required_approvals": required_approvals})
    return plan


def _read_plan(store, run_id: str) -> dict[str, Any]:
    path = store.run_dir(run_id) / "plan.json"
    if not path.is_file(): raise StateError("Run has no execution plan; invoke `delegate plan` first")
    return json.loads(path.read_text(encoding="utf-8"))


def _execute_one(store, run_id: str, task: dict[str, Any], assignment: dict[str, Any], config: dict[str, Any], project_root: Path, trusted_repository: bool, attempt: int = 1) -> dict[str, Any]:
    task_id = task["task_id"]
    agent_id = assignment["agent"]
    instance = assignment["instance"]
    idempotency_key = f"{task_id}:{agent_id}:{instance}:attempt-{attempt}"
    execution = store.create_execution(run_id, task_id, {
        "agent": agent_id, "runtime": assignment["runtime"], "role": assignment["role"], "profile": assignment["profile"],
        "requested_model": assignment.get("requested_model"), "effective_model": None,
        "requested_effort": assignment.get("requested_effort"), "effective_effort": None,
        "selection_reason": assignment.get("selection_reason"), "adapter_version": assignment.get("adapter_version"),
        "cli_version": assignment.get("cli_version"), "worktree": None,
        "instance": instance, "attempt": attempt,
    }, idempotency_key=idempotency_key)
    worktrees = WorktreeManager(project_root, store)
    artifacts = ArtifactManager(config, store)
    verifier = Verifier(config, store)
    runtime_preference = assignment["runtime"]
    runtime = None
    run_record = store.get_run(run_id)
    assignment_explicit_herdr = bool(assignment.get("runtime_explicit") or run_record.get("runtime_preference_explicit") or config.get("_user_runtime_preference") == "herdr")
    cwd = project_root
    try:
        runtime, runtime_info = select_runtime(runtime_preference, config, store, explicit_selection=assignment_explicit_herdr)
        if task.get("modifies_repository") and assignment.get("isolation") == "worktree":
            record = worktrees.create(run_id, task_id, execution["execution_id"])
            cwd = Path(record["path"])
            store.update_execution(run_id, execution["execution_id"], {"worktree": record})
        elif task.get("modifies_repository") and assignment.get("isolation") == "shared":
            require_operation_approval(store, run_id, f"shared-write:{run_id}:{task_id}", True)
        raw_prompt = compose_prompt(
            task, Path(__file__).resolve().parents[2], project_root,
            trusted_repository=trusted_repository,
            max_transfer_chars=int(config.get("context", {}).get("max_transfer_chars", 24000)),
        )
        prompt = redact_text(raw_prompt, config)
        prompt_was_redacted = prompt != raw_prompt
        if prompt_was_redacted:
            store.append_event(run_id, "prompt.credentials_redacted", {
                "task_id": task_id, "execution_id": execution["execution_id"],
                "note": "Credential-like content was redacted before agent submission",
            })
    except Exception as exc:
        current = store.get_execution(run_id, execution["execution_id"])
        mapped = "blocked" if isinstance(exc, (AuthorizationError, ConfigurationError, RuntimeUnavailable, ApprovalRequired)) else "failed"
        terminal = mapped if mapped in {"blocked", "failed"} else "failed"
        if current.get("status") in {"created", "starting", "submitted", "running", "blocked", "unknown"}:
            try:
                store.update_execution(run_id, execution["execution_id"], {
                    "errors": [f"{type(exc).__name__}: {exc}"],
                    "failure_classification": "permission_denied" if mapped == "blocked" else "startup_failure",
                }, status=terminal)
            except Exception:
                pass
        result = Result(
            run_id=run_id, task_id=task_id, execution_id=execution["execution_id"], agent=agent_id,
            runtime=runtime.runtime_id if runtime is not None else "unknown",
            role=assignment["role"], profile=assignment["profile"], status=mapped,
            summary=f"Execution could not be prepared: {type(exc).__name__}: {exc}",
            artifacts=[], evidence=[], requires_human_review=True,
            error={"classification": "permission_denied" if mapped == "blocked" else "execution_error", "message": str(exc)},
        ).to_dict()
        store.write_result(run_id, task_id, execution["execution_id"], result)
        return {"execution_id": execution["execution_id"], "status": mapped, "verification": "not_run", "accepted": False, "result": result, "error": str(exc)}
    try:
        execution_task = {**task, "requested_model": assignment.get("requested_model"), "requested_effort": assignment.get("requested_effort")}
        if runtime.runtime_id == "headless":
            from .runtimes.headless import HeadlessRuntime
            output = HeadlessRuntime(config, store).execute(run_id, execution, execution_task, prompt, cwd)
            adapter = output.pop("adapter", None)
        else:
            output = runtime.execute(run_id, execution, execution_task, prompt, cwd)
            adapter = None
        if output.get("status") == "unknown":
            process_status = "unknown"
        else:
            process_status = output.get("status", "failed")
        artifact_records = []
        process_dir = store.run_dir(run_id) / "executions" / execution["execution_id"]
        for filename in ("stdout.txt", "stderr.txt"):
            path = process_dir / filename
            if path.exists():
                artifact_records.append(artifacts.collect_file(run_id, task_id, execution["execution_id"], path, process_dir, source="agent-process", trust="untrusted", artifact_type="log"))
        if cwd != project_root:
            diff_data = worktrees.collect_diff(run_id, execution["execution_id"])
            diff_path = Path(diff_data["diff_path"])
            if diff_path.is_file() and diff_path.stat().st_size:
                artifact_records.append(artifacts.collect_file(run_id, task_id, execution["execution_id"], diff_path, store.run_dir(run_id), source="worktree-manager", trust="untrusted", artifact_type="diff"))
            for relative in diff_data["untracked_files"]:
                if relative.startswith(".git/"):
                    continue
                source = (cwd / relative)
                if source.is_file():
                    try:
                        artifact_records.append(artifacts.collect_file(run_id, task_id, execution["execution_id"], source, cwd, source="worktree", trust="untrusted"))
                    except Exception as exc:
                        store.update_execution(run_id, execution["execution_id"], {"warnings": [f"Artifact collection skipped {relative}: {type(exc).__name__}: {exc}"]})
        for expected in task.get("expected_artifacts", []):
            if isinstance(expected, str): rel = expected
            elif isinstance(expected, dict): rel = expected.get("path")
            else: continue
            if rel:
                path = cwd / rel
                if path.exists():
                    try: artifact_records.append(artifacts.collect_file(run_id, task_id, execution["execution_id"], path, cwd, source="agent", trust="untrusted"))
                    except Exception as exc: store.append_event(run_id, "artifact.collection_warning", {"path": rel, "error": str(exc)}, task_id, execution["execution_id"])
        verification = verifier.verify(run_id, task, execution, cwd) if process_status == "completed" else {
            "schema_version": "1.0", "run_id": run_id, "task_id": task_id, "execution_id": execution["execution_id"],
            "status": "not_run", "evidence": [], "verifier": "delegate-independent-local-verifier", "created_at": utc_now()}
        if process_status != "completed":
            # Persist explicit verification status even when agent execution failed.
            store.write_verification(run_id, task_id, execution["execution_id"], verification)
        summary = output.get("summary") or output.get("stdout", "").strip() or output.get("stderr", "").strip() or f"Agent execution {process_status}"
        result = Result(
            run_id=run_id, task_id=task_id, execution_id=execution["execution_id"],
            agent=agent_id, runtime=runtime.runtime_id, role=assignment["role"], profile=assignment["profile"],
            status=process_status if process_status in {"completed", "failed", "blocked", "timed_out", "cancelled", "unknown"} else "invalid",
            summary=summary[:int(config.get("context", {}).get("max_summary_chars", 12000))],
            artifacts=artifact_records, evidence=(verification.get("evidence", []) if verification.get("status") != "not_run" else []),
            requires_human_review=verification.get("status") != "passed" or runtime.runtime_id == "herdr",
            requested_model=assignment.get("requested_model"), effective_model=None,
            requested_effort=assignment.get("requested_effort"), effective_effort=None,
            warnings=list(output.get("warnings", [])) + (["Credential-like content was redacted before prompt submission"] if locals().get("prompt_was_redacted", False) else []),
            error=output.get("error"),
        )
        result_data = result.to_dict()
        store.write_result(run_id, task_id, execution["execution_id"], result_data)
        return {"execution_id": execution["execution_id"], "status": process_status, "verification": verification.get("status"),
                "accepted": verification.get("status") == "passed", "result": result_data, "worktree": str(cwd) if cwd != project_root else None}
    except Exception as exc:
        current = store.get_execution(run_id, execution["execution_id"])
        if current.get("status") in {"created", "starting", "submitted", "running", "blocked", "unknown"}:
            mapped = "blocked" if isinstance(exc, (AuthorizationError, ConfigurationError, RuntimeUnavailable)) else "failed"
            try: store.update_execution(run_id, execution["execution_id"], {"errors": [f"{type(exc).__name__}: {exc}"], "failure_classification": "permission_denied" if mapped == "blocked" else "startup_failure"}, status=mapped)
            except Exception: pass
        result = Result(
            run_id=run_id, task_id=task_id, execution_id=execution["execution_id"], agent=agent_id,
            runtime=runtime.runtime_id if runtime is not None else "unknown",
            role=assignment["role"], profile=assignment["profile"], status="blocked" if isinstance(exc, (AuthorizationError, ConfigurationError, RuntimeUnavailable)) else "failed",
            summary=f"Execution could not complete: {type(exc).__name__}: {exc}", artifacts=[], evidence=[], requires_human_review=True,
            error={"classification": "permission_denied" if isinstance(exc, AuthorizationError) else "execution_error", "message": str(exc)},
        ).to_dict()
        try: store.write_result(run_id, task_id, execution["execution_id"], result)
        except Exception: pass
        return {"execution_id": execution["execution_id"], "status": result["status"], "verification": "not_run", "accepted": False, "result": result, "error": str(exc)}


def execute_run(store, run_id: str, config: dict[str, Any], project_root: Path, trusted_repository: bool = False, explicit_execute: bool = False) -> dict[str, Any]:
    plan = _read_plan(store, run_id)
    current_run = store.get_run(run_id)
    if current_run.get("status") in {"completed", "failed", "cancelled", "abandoned"}:
        return {"run_id": run_id, "status": current_run.get("status"),
                "summary": current_run.get("summary", {}), "tasks": store.list_tasks(run_id),
                "execution_results": {}, "note": "Run is already terminal; no work was started"}
    if store.run_cancel_requested(run_id):
        return {"run_id": run_id, "status": current_run.get("status"),
                "summary": current_run.get("summary", {}), "tasks": store.list_tasks(run_id),
                "execution_results": {}, "note": "Run cancellation is already in progress; resume is suppressed"}
    for operation in plan.get("required_approvals", []):
        if not store.has_approval(run_id, operation):
            raise ApprovalRequired(f"Plan requires explicit approval for {operation!r}")
    if plan["mode"] == "single": global_limit = 1
    else: global_limit = max(1, int(plan.get("max_parallel", 1)))
    run = store.get_run(run_id)
    started_at = run.get("started_at") or utc_now()
    store.update_run(run_id, {"started_at": started_at}, status="running")
    by_id = {item["task_id"]: item for item in plan["tasks"]}
    task_results: dict[str, list[dict[str, Any]]] = {}
    per_agent_limits = plan.get("per_agent_parallel", {})
    semaphores: dict[str, threading.Semaphore] = {}
    for assignment in (a for item in plan["tasks"] for a in item["assignments"]):
        agent = assignment["agent"]
        limit = int(per_agent_limits.get(agent, global_limit))
        if limit < 1: raise ConfigurationError(f"Per-agent concurrency for {agent} must be positive")
        semaphores.setdefault(agent, threading.Semaphore(limit))
    run_limit = int(config.get("execution", {}).get("max_run_seconds", 14400))
    try:
        started_dt = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        run_started_epoch = started_dt.timestamp()
    except (TypeError, ValueError) as exc:
        raise StateError(f"Persisted Run started_at is invalid; cannot enforce run time budget: {started_at!r}") from exc

    def run_assignment(task_record, assignment, attempt=1):
        with semaphores[assignment["agent"]]:
            if store.run_cancel_requested(run_id):
                return {"status": "cancelled", "verification": "not_run", "accepted": False,
                        "summary": "Assignment not started because Run cancellation was requested"}
            return _execute_one(store, run_id, task_record, assignment, config, project_root, trusted_repository, attempt)

    pending = {task_id for task_id in plan["tasks_in_order"] if store.get_task(run_id, task_id)["status"] in {"pending", "ready"}}
    while pending:
        if store.run_cancel_requested(run_id):
            for task_id in sorted(pending):
                task = store.get_task(run_id, task_id)
                if task["status"] in {"pending", "ready"}:
                    store.update_task(run_id, task_id, {"cancel_reason": "Run cancellation requested"}, status="cancelled")
                pending.discard(task_id)
            break
        if run_limit and time.time() - run_started_epoch > run_limit:
            for task_id in sorted(pending):
                task = store.get_task(run_id, task_id)
                if task["status"] in {"pending", "ready"}:
                    store.update_task(run_id, task_id, {"failure_classification": "timeout", "blocked_reason": "Run time budget exceeded"}, status="blocked")
            break
        ready: list[str] = []
        progress = False
        for task_id in plan["tasks_in_order"]:
            if task_id not in pending: continue
            task = store.get_task(run_id, task_id)
            dep_states = [store.get_task(run_id, dep) for dep in task.get("dependencies", [])]
            if any(dep["status"] in {"failed", "blocked", "cancelled"} or (dep["status"] == "completed" and not dep.get("accepted", False)) for dep in dep_states):
                if task["status"] in {"pending", "ready"}:
                    store.update_task(run_id, task_id, {"blocked_reason": "A dependency failed or has not been accepted"}, status="blocked")
                pending.remove(task_id); progress = True
            elif all(dep["status"] == "completed" and dep.get("accepted", False) for dep in dep_states):
                context = _dependency_context(store, run_id, task)
                if task["status"] == "pending":
                    store.update_task(run_id, task_id, {"dependency_context": context}, status="ready")
                elif task["status"] == "ready":
                    store.update_task(run_id, task_id, {"dependency_context": context})
                if task["status"] in {"ready", "pending"}: ready.append(task_id)
            # Otherwise dependencies are still pending/running.
        if not ready:
            if not progress:
                break
            continue
        futures = {}
        with ThreadPoolExecutor(max_workers=global_limit, thread_name_prefix="delegate") as executor:
            for task_id in ready:
                task = store.get_task(run_id, task_id)
                if task["status"] == "ready": store.update_task(run_id, task_id, {}, status="running")
                plan_item = by_id[task_id]
                executions = []
                for assignment in plan_item["assignments"]:
                    executions.append(executor.submit(run_assignment, store.get_task(run_id, task_id), assignment, int(task.get("restart_count", 0)) + 1))
                futures[task_id] = executions
            for task_id, task_futures in futures.items():
                outputs = []
                for future in as_completed(task_futures):
                    try: outputs.append(future.result())
                    except Exception as exc: outputs.append({"status": "failed", "accepted": False, "error": f"{type(exc).__name__}: {exc}"})
                task_results[task_id] = outputs
                all_completed = bool(outputs) and all(x.get("status") == "completed" for x in outputs)
                is_redundant = len(outputs) > 1
                all_verified = all(x.get("verification") == "passed" for x in outputs)
                cancelled_output = any(x.get("status") == "cancelled" for x in outputs)
                if is_redundant:
                    # No majority rule: even unanimity needs evidence/adjudication.
                    accepted = False
                    final_status = ("cancelled" if cancelled_output else "completed" if all_completed else
                                    ("blocked" if any(x.get("status") in {"blocked", "unknown"} for x in outputs) else "failed"))
                    verification_status = "adjudication_required" if all_completed else "inconclusive"
                else:
                    accepted = all_completed and all_verified
                    final_status = ("cancelled" if cancelled_output else "completed" if all_completed else
                                    ("blocked" if any(x.get("status") in {"blocked", "unknown"} for x in outputs) else "failed"))
                    verification_status = "passed" if accepted else (outputs[0].get("verification", "not_run") if outputs else "not_run")
                store.update_task(run_id, task_id, {"execution_summaries": [{k: v for k, v in x.items() if k != "result"} for x in outputs],
                                                   "verification_status": verification_status, "accepted": accepted,
                                                   "requires_human_review": not accepted}, status=final_status)
                pending.remove(task_id)
        # Each wave is a dependency layer; next layer begins only with accepted parents.

    # Mark remaining Tasks according to the reason scheduling stopped.
    for task_id in list(pending):
        task = store.get_task(run_id, task_id)
        if task["status"] not in {"pending", "ready"}:
            continue
        if store.run_cancel_requested(run_id):
            store.update_task(run_id, task_id, {"cancel_reason": "Run cancellation requested"}, status="cancelled")
            continue
        dep_states = [store.get_task(run_id, dep) for dep in task.get("dependencies", [])]
        if any(dep["status"] in {"failed", "blocked", "cancelled"} or (dep["status"] == "completed" and not dep.get("accepted", False)) for dep in dep_states):
            store.update_task(run_id, task_id, {"blocked_reason": "A dependency failed or has not been accepted"}, status="blocked")
    tasks = store.list_tasks(run_id)
    all_accepted = bool(tasks) and all(t["status"] == "completed" and t.get("accepted", False) for t in tasks)
    all_terminal = bool(tasks) and all(t["status"] in {"completed", "failed", "blocked", "cancelled"} for t in tasks)
    cancellation_requested = store.run_cancel_requested(run_id)
    active_executions = [e for e in store.list_executions(run_id) if e.get("status") in {"created", "starting", "submitted", "running", "blocked", "unknown"}]
    if cancellation_requested:
        final_run_status = "blocked" if active_executions else "cancelled"
        cancel_status = "outcome_unknown" if active_executions else "terminated"
        try:
            store.update_run_cancellation(run_id, cancel_status, {
                "active_execution_ids": [e["execution_id"] for e in active_executions],
                "terminated_at": utc_now() if not active_executions else None,
            })
        except StateError:
            pass
    elif all_accepted:
        final_run_status = "completed"
    elif all_terminal:
        final_run_status = "partial" if any(t["status"] == "completed" for t in tasks) else "failed"
    else:
        final_run_status = "partial"
    summary = {
        "total_tasks": len(tasks), "completed": sum(t["status"] == "completed" for t in tasks),
        "accepted": sum(t.get("accepted", False) for t in tasks),
        "failed": sum(t["status"] == "failed" for t in tasks),
        "blocked": sum(t["status"] == "blocked" for t in tasks),
        "mode": plan["mode"], "cost": "unknown",
    }
    store.update_run(run_id, {"summary": summary}, status=final_run_status)
    store.append_event(run_id, "run.execution_finished", summary)
    return {"run_id": run_id, "status": final_run_status, "summary": summary, "tasks": tasks, "execution_results": task_results}


def adjudicate_task(store, run_id: str, task_id: str, decision: str, reason: str, execution_id: str | None = None, adjudicator: str = "delegate-skill") -> dict[str, Any]:
    if decision not in {"accept", "reject", "inconclusive"}:
        raise ConfigurationError("Adjudication decision must be accept, reject, or inconclusive")
    if not reason.strip(): raise ConfigurationError("Adjudication requires an evidence-based reason")
    task = store.get_task(run_id, task_id)
    if task["status"] != "completed": raise StateError("Only completed tasks can be adjudicated")
    executions = store.list_executions(run_id)
    relevant = [e for e in executions if e["task_id"] == task_id and (execution_id is None or e["execution_id"] == execution_id)]
    if not relevant: raise StateError("No matching execution exists for adjudication")
    if decision == "accept" and len(relevant) > 1:
        raise StateError("Accepting a redundant Task requires --execution-id to select the exact accepted Execution; consensus alone is not an integration choice")
    if decision == "accept" and relevant[0].get("status") != "completed":
        raise StateError("Only a completed Execution can be explicitly accepted")
    # The Skill supplies evidence-based reasoning; storage binds acceptance to
    # the exact Execution whose artifacts may later be integrated.
    accepted = decision == "accept"
    accepted_ids = [relevant[0]["execution_id"]] if accepted else []
    store.update_task(run_id, task_id, {"accepted": accepted, "accepted_execution_ids": accepted_ids,
                                       "verification_status": "adjudicated_accepted" if accepted else decision,
                                       "adjudication": {"decision": decision, "reason": reason, "adjudicator": adjudicator,
                                                        "execution_ids": [e["execution_id"] for e in relevant],
                                                        "accepted_execution_ids": accepted_ids, "created_at": utc_now()} })
    store.append_event(run_id, "task.adjudicated", {"task_id": task_id, "decision": decision, "reason": reason, "adjudicator": adjudicator})
    tasks = store.list_tasks(run_id)
    all_accepted = bool(tasks) and all(item.get("status") == "completed" and item.get("accepted") for item in tasks)
    if all_accepted:
        run_state = store.get_run(run_id)
        summary = dict(run_state.get("summary") or {})
        summary.update({"total_tasks": len(tasks), "completed": sum(item.get("status") == "completed" for item in tasks),
                        "accepted": sum(bool(item.get("accepted")) for item in tasks),
                        "failed": sum(item.get("status") == "failed" for item in tasks),
                        "blocked": sum(item.get("status") == "blocked" for item in tasks)})
        store.update_run(run_id, {"summary": summary}, status="completed")
        store.append_event(run_id, "run.accepted", {"summary": summary})
    return store.get_task(run_id, task_id)
