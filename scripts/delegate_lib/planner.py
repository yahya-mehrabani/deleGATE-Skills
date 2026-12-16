"""Turn a proposed plan into validated, resolved tasks, a preview and approval gates."""
from __future__ import annotations

import copy
import os
import re

from . import SCHEMA_VERSION, adapters, config as configuration, definitions, schema, worktree
from .runtimes import HerdrRuntime
from .security import build_env
from .store import Store
from .util import DelegateError, canonical_hash, check_id, new_id, now

SHELL_META = re.compile(r"[;&|<>$`\n()]")
ENFORCED = ("sandbox", "tool_restriction")


def fail(message: str, code: str = "invalid_plan"):
    raise DelegateError(code, message, exit_code=2)


def nesting_guard(config: dict, plan_hash: str = None, store: Store = None):
    """Nested delegation is off by default; when on, depth, cycles and total size are bounded."""
    depth = int(os.environ.get("DELEGATE_DEPTH") or 0)
    if not depth:
        return
    nested = config["delegation"]["nested"]
    if not nested["enabled"]:
        raise DelegateError("nested_delegation_disabled", "A delegated agent may not start further delegation")
    if depth > nested["max_depth"]:
        raise DelegateError("delegation_depth_exceeded", f"Maximum delegation depth is {nested['max_depth']}")
    if plan_hash and plan_hash in (os.environ.get("DELEGATE_ANCESTRY") or "").split(","):
        raise DelegateError("delegation_cycle", "This plan is identical to one of its ancestors")
    if store:
        used = sum(len(store.executions(r)) for r in store.list_runs() if store.manifest(r).get("depth", 0) > 0)
        if used >= nested["max_executions"]:
            raise DelegateError("delegation_budget_exceeded", "The nested execution budget is used up")


def expand_redundancy(specs: list, mode: str) -> list:
    """Each replica is an independent task; dependents and adjudicators wait for all of them."""
    out, groups = [], {}
    for spec in specs:
        redundancy = spec.get("redundancy")
        if not redundancy:
            out.append(spec)
            continue
        pool = redundancy.get("agents") or spec.get("agents")
        count = redundancy.get("count") or (len(pool) if pool else 2)
        if count < 2 or count > 8:
            fail(f"Task {spec['id']}: redundancy needs between 2 and 8 replicas")
        names = []
        for index in range(count):
            replica = {k: v for k, v in spec.items() if k != "redundancy"}
            replica["id"] = f"{spec['id']}-{index + 1}"
            replica["_group"] = spec["id"]
            replica["_pool"] = pool
            replica["_index"] = index
            out.append(replica)
            names.append(replica["id"])
        groups[spec["id"]] = names
    for spec in out:
        deps = []
        for dep in spec.get("depends_on", []):
            deps += groups.get(dep, [dep])
        target = spec.get("adjudicates")
        if target:
            if target not in groups:
                fail(f"Task {spec['id']} adjudicates {target!r}, which is not a redundant task")
            deps += groups[target]
        spec["depends_on"] = list(dict.fromkeys(deps))
    if mode == "redundant" and not groups:
        fail("mode 'redundant' needs at least one task with a 'redundancy' block")
    return out


def topological_order(specs: list) -> list:
    by_id = {s["id"]: s for s in specs}
    state, order = {}, []

    def visit(task_id, trail):
        if state.get(task_id) == 2:
            return
        if state.get(task_id) == 1:
            fail("Dependency cycle: " + " -> ".join(trail + [task_id]))
        state[task_id] = 1
        for dep in by_id[task_id].get("depends_on", []):
            if dep not in by_id:
                fail(f"Task {task_id} depends on unknown task {dep!r}")
            visit(dep, trail + [task_id])
        state[task_id] = 2
        order.append(task_id)

    for spec in specs:
        visit(spec["id"], [])
    return order


class Probe:
    """Cache of discovery answers, so each CLI is asked once per plan."""

    def __init__(self, cfg: dict):
        self.cfg, self.cache = cfg, {}

    def __call__(self, agent_id: str) -> dict:
        if agent_id not in self.cache:
            adapter = adapters.get(agent_id, self.cfg["agents"]["config"].get(agent_id, {}))
            path = adapter.resolve()
            auth = adapter.auth_status(build_env(self.cfg, adapter.settings)) if path else None
            self.cache[agent_id] = {"adapter": adapter, "path": path, "auth": auth}
        return self.cache[agent_id]


def choose_agent(spec: dict, cfg: dict, requested, probe: Probe):
    allow, restrict = cfg["agents"]["allow"], cfg["agents"]["restrict"]
    if spec.get("_pool"):
        candidates, source = spec["_pool"], "redundancy pool"
    elif spec.get("agent"):
        candidates, source = [spec["agent"]], "named for this task"
    elif spec.get("agents"):
        candidates, source = spec["agents"], "eligible agents of the task"
    elif requested:
        candidates, source = requested, "agents requested by the user"
    elif allow:
        candidates, source = allow, "configured allowlist order"
    else:
        candidates, source = list(adapters.ADAPTERS), "default discovery order"
    eligible, rejected = [], []
    for agent_id in candidates:
        if agent_id not in adapters.ADAPTERS:
            fail(f"Unsupported agent {agent_id!r}", "unsupported_agent")
        why = None
        if requested and agent_id not in requested:
            why = "not among the agents the user requested"
        elif allow is not None and agent_id not in allow:
            why = "not in the authorized allowlist"
        elif restrict is not None and agent_id not in restrict:
            why = "excluded by the repository's allowlist"
        else:
            info = probe(agent_id)
            if not info["path"]:
                why = "not installed"
            elif info["auth"] is False:
                why = "not authenticated"
        if why:
            rejected.append(f"{agent_id}: {why}")
        else:
            eligible.append(agent_id)
    if not eligible:
        fail(f"Task {spec['id']}: no eligible agent ({'; '.join(rejected)})", "no_eligible_agent")
    if spec.get("_pool"):
        if rejected:
            fail(f"Task {spec['id']}: redundancy pool has ineligible agents ({'; '.join(rejected)})",
                 "no_eligible_agent")
        return eligible[spec["_index"] % len(eligible)], source
    return eligible[0], source


def choose_model(spec: dict, agent_cfg: dict, adapter):
    """Precedence: user instruction > user task profile > orchestrator choice > configured > agent default."""
    allowed = configuration.allowed_models(agent_cfg)
    preset = agent_cfg.get("task_profiles", {}).get(spec["profile"])
    model, effort = spec.get("model"), spec.get("effort")
    chosen = bool(model or effort)
    if chosen and spec.get("model_source") == "user":
        reason = "explicit user instruction"
    elif preset:
        model, effort, reason = preset.get("model"), preset.get("effort"), "user task-profile configuration"
    elif chosen:
        reason = "orchestrator selection: " + (spec.get("selection_reason") or "no reason given")
    elif "model" in agent_cfg:
        reason = "fixed agent configuration"
    elif allowed:
        reason = "first allowed combination"
    else:
        reason = "agent default (no model configured)"
    if not model:
        model = agent_cfg.get("model")
    if not effort and "model" in agent_cfg and model == agent_cfg["model"]:
        effort = agent_cfg.get("effort")
    if allowed:
        table = dict(allowed)
        if not model:
            model = next((n for n, e in allowed if not effort or not e or effort in e), allowed[0][0])
        if model not in table:
            fail(f"Task {spec['id']}: model {model!r} is not in the allowed list for {adapter.id}", "model_not_allowed")
        if not effort and table[model]:
            effort = "high" if "high" in table[model] else table[model][0]
        if effort and table[model] and effort not in table[model]:
            fail(f"Task {spec['id']}: effort {effort!r} is not allowed with model {model!r}", "effort_not_allowed")
    elif not effort:
        effort = agent_cfg.get("effort")
    if effort and effort not in adapter.effort_map:
        fail(f"Task {spec['id']}: {adapter.id} does not support effort {effort!r} "
             f"(supported: {', '.join(adapter.effort_map)})", "unsupported_effort")
    if model and adapter.model_needs_provider and "/" not in model:
        fail(f"Task {spec['id']}: {adapter.id} models are written provider/model", "model_not_allowed")
    return model, effort, reason


def command_preapproved(command: str, allowed: list) -> bool:
    if SHELL_META.search(command):
        return False
    return any(command == prefix or command.startswith(prefix + " ") for prefix in allowed)


def prepare(plan: dict, loaded: dict):
    """Validate and resolve. Returns (manifest, tasks, preview). Writes nothing."""
    schema.validate(plan, "plan", "invalid_plan")
    cfg, root, is_git = loaded["config"], loaded["root"], loaded["is_git"]
    trusted = loaded["trusted"]
    warnings = list(loaded["warnings"])
    requested = plan.get("agents_requested")
    mode = plan.get("mode") or cfg["delegation"]["default_mode"]
    original = plan["tasks"]
    ids = [s["id"] for s in original]
    if len(ids) != len(set(ids)):
        fail("Task ids must be unique")
    if mode == "single" and (len(original) != 1 or original[0].get("redundancy")):
        fail("mode 'single' means exactly one task without redundancy")
    specs = expand_redundancy(copy.deepcopy(original), mode)
    for spec in specs:
        check_id(spec["id"], "task")
    if len({s["id"] for s in specs}) != len(specs):
        fail("A replica id collides with another task id")
    order = topological_order(specs)
    by_id = {s["id"]: s for s in specs}
    roles = definitions.load("roles", root, trusted)
    profiles = definitions.load("profiles", root, trusted)
    git_state = worktree.inspect(root) if is_git else {"head": None, "branch": None, "modified": [], "untracked": []}
    herdr_ready, herdr_reason = HerdrRuntime().available()
    runtime_requested = plan.get("runtime") or cfg["runtime"]
    if runtime_requested == "herdr" and not herdr_ready:
        raise DelegateError("runtime_unavailable", f"Herdr was requested but is unavailable: {herdr_reason}")
    probe = Probe(cfg)
    resolved, needs_auth, unapproved_commands = {}, set(), set()

    for task_id in order:
        spec = by_id[task_id]
        role = definitions.require(roles, spec["role"], "role")
        profile = definitions.require(profiles, spec["profile"], "profile")
        for item in (role, profile):
            if item["source"] == "repository":
                warnings.append(f"Using repository-defined {item['name']} from {item['path']}")
        modifies = spec.get("modifies", bool(profile["meta"].get("modifies", False)))
        permission = spec.get("permission") or ("workspace_write" if modifies else "read_only")
        if modifies and permission == "read_only":
            fail(f"Task {task_id} modifies files but asks for read_only")
        if not modifies and permission != "read_only":
            fail(f"Task {task_id}: set modifies: true to grant write access")

        agent_id, why = choose_agent(spec, cfg, requested, probe)
        info = probe(agent_id)
        adapter = info["adapter"]
        if info["auth"] is None:
            warnings.append(f"{agent_id}: authentication could not be checked")
        if cfg["agents"]["allow"] is None and not (requested and agent_id in requested):
            needs_auth.add(agent_id)
        model, effort, model_reason = choose_model(spec, cfg["agents"]["config"].get(agent_id, {}), adapter)

        runtime = runtime_requested
        if runtime == "auto":
            runtime = "herdr" if cfg["herdr"]["enabled"] and herdr_ready else "headless"
        if runtime == "herdr" and effort and not adapter.herdr_effort:
            if runtime_requested == "herdr":
                fail(f"{agent_id} cannot set effort in Herdr sessions", "unsupported_capability")
            runtime = "headless"
            warnings.append(f"{task_id}: headless used because {agent_id} cannot set effort under Herdr")

        dependency_changes = any(resolved[d]["modifies"] for d in _closure(by_id, task_id))
        if any(resolved[d]["modifies"] and resolved[d]["isolation"] == "shared" for d in _closure(by_id, task_id)) \
                and (spec.get("isolation") or cfg["execution"]["isolation"]) == "worktree" and modifies:
            fail(f"Task {task_id} cannot use a worktree on top of a shared-directory change")
        if modifies:
            isolation = spec.get("isolation") or cfg["execution"]["isolation"]
            if isolation == "worktree" and not git_state["head"]:
                fail(f"Task {task_id}: worktree isolation needs a Git repository with at least one commit; "
                     "use isolation 'shared' only if the user accepts direct edits", "not_a_git_repository")
        else:
            wants = (spec.get("isolation") == "worktree" or dependency_changes or runtime == "herdr"
                     or adapter.read_only_enforcement not in ENFORCED)
            isolation = "worktree" if wants and git_state["head"] else "shared"
            if wants and not git_state["head"]:
                warnings.append(f"{task_id}: no Git repository, so read-only access relies on the agent's own limits")

        verify = dict(spec.get("verify") or {})
        verify.setdefault("commands", [])
        verify.setdefault("accept", "auto" if verify["commands"] else "review")
        if verify["accept"] == "auto" and modifies and not verify["commands"]:
            fail(f"Task {task_id}: a modifying task needs verify.commands to be accepted automatically")
        unapproved_commands |= {c for c in verify["commands"]
                                if not command_preapproved(c, cfg["verification"]["allow_commands"])}
        agent_cfg = cfg["agents"]["config"].get(agent_id, {})
        timeout = min(spec.get("timeout_seconds") or agent_cfg.get("timeout_seconds")
                      or cfg["execution"]["timeout_seconds"], cfg["execution"]["timeout_seconds"])
        clean = {k: v for k, v in spec.items() if not k.startswith("_")}
        clean.update(agent=agent_id, model=model, effort=effort, runtime=runtime, modifies=modifies,
                     permission=permission, isolation=isolation, verify=verify, timeout_seconds=timeout,
                     adapter_version=adapter.adapter_version,
                     selection_reason=f"agent: {why}; model: {model_reason}")
        resolved[task_id] = clean

    tasks_view = [resolved[t] for t in order]
    if any(t["isolation"] == "worktree" for t in tasks_view) and (git_state["modified"] or git_state["untracked"]):
        warnings.append(f"Your tree has {len(git_state['modified'])} modified and {len(git_state['untracked'])} "
                        "untracked file(s). Agents working in worktrees will NOT see them.")
    if any(t["runtime"] == "herdr" for t in tasks_view) and cfg["security"]["environment_policy"] == "allowlist":
        warnings.append("Herdr panes inherit the Herdr server's environment; the allowlist cannot be applied")

    level = {}
    for task_id in order:
        level[task_id] = 1 + max((level[d] for d in by_id[task_id].get("depends_on", [])), default=0)
    widths = [list(level.values()).count(n) for n in set(level.values())]
    max_parallel = min(cfg["execution"]["max_parallel"], plan.get("max_parallel") or cfg["execution"]["max_parallel"])
    full = [t["id"] for t in tasks_view if t["permission"] == "full"]
    shared_writers = [t["id"] for t in tasks_view if t["modifies"] and t["isolation"] == "shared"]
    redundant = any(s.get("_group") for s in specs)
    writers = [t["id"] for t in tasks_view if t["modifies"]]
    parallel_writers = max((sum(1 for t in writers if level[t] == n) for n in set(level.values())), default=0)
    if full or shared_writers or parallel_writers > 1 or redundant:
        risk = "high"
    elif writers or len(tasks_view) > 1:
        risk = "medium"
    else:
        risk = "low"

    gates = []

    def gate(name, subject, why):
        gates.append({"gate": name, "subject": subject, "subject_hash": canonical_hash(subject), "why": why})

    if needs_auth:
        gate("authorize-agents", {"agents": sorted(needs_auth)},
             "No allowlist is configured and the user did not name these agents")
    if full:
        if not cfg["security"]["allow_full_permission"]:
            fail("'full' permission is disabled; only user-level security.allow_full_permission enables it",
                 "permission_denied")
        gate("full-permission", {"tasks": full}, "These agents run without sandbox or permission checks")
    if shared_writers:
        gate("shared-write", {"tasks": shared_writers}, "These agents edit your working directory directly")
    if unapproved_commands:
        gate("verify-commands", {"commands": sorted(unapproved_commands)},
             "Delegate will run these commands itself, against agent-written code")
    herdr_tasks = [t["id"] for t in tasks_view if t["runtime"] == "herdr"]
    if herdr_tasks and not cfg["herdr"]["enabled"]:
        gate("herdr", {"tasks": herdr_tasks}, "Herdr needs explicit opt-in")
    if herdr_tasks and cfg["security"]["environment_policy"] == "allowlist":
        gate("herdr-environment", {"tasks": herdr_tasks}, "The environment allowlist cannot be applied in Herdr panes")
    policy = cfg["delegation"]["require_plan_approval"]
    significant = max(widths) > cfg["delegation"]["fan_out_threshold"] or redundant or risk == "high"
    if policy == "always" or (policy == "auto" and significant):
        gate("plan", {"tasks": [[t["id"], t["agent"], t["model"], t["effort"], t["permission"], t["isolation"],
                                 t["runtime"], t["objective"], t["verify"]["commands"]] for t in tasks_view],
                      "max_parallel": max_parallel},
             "Large, redundant or high-risk fan-out" if significant else "Plan approval is always required")

    preview = {"request": plan["request"], "mode": mode, "risk": risk, "max_parallel": max_parallel,
               "tasks": [{k: t.get(k) for k in ("id", "title", "agent", "role", "profile", "model", "effort",
                                                "runtime", "isolation", "permission", "depends_on", "verify",
                                                "expected_artifacts", "timeout_seconds", "selection_reason")}
                         for t in tasks_view],
               "approvals_required": [{"gate": g["gate"], "why": g["why"], "subject": g["subject"]} for g in gates],
               "warnings": list(dict.fromkeys(warnings)),
               "budgets": {"run_seconds": cfg["execution"]["run_budget_seconds"],
                           "cost_usd": cfg["execution"]["cost_budget_usd"], "cost_estimate": "not estimable"}}
    run_id = new_id("run")
    ancestry = [x for x in (os.environ.get("DELEGATE_ANCESTRY") or "").split(",") if x]
    manifest = {"schema_version": SCHEMA_VERSION, "run_id": run_id, "created_at": now(),
                "parent_run_id": os.environ.get("DELEGATE_RUN_ID"), "request": plan["request"],
                "plan": plan, "plan_hash": canonical_hash({"plan": plan, "root": str(root)}),
                "repo_root": str(root), "is_git": is_git, "base_commit": git_state["head"],
                "base_branch": git_state["branch"], "config": cfg, "config_warnings": loaded["warnings"],
                "repo_trusted": trusted, "task_order": order, "max_parallel": max_parallel,
                "runtime_requested": runtime_requested, "agents_requested": requested, "risk": risk,
                "ancestry": ancestry, "depth": int(os.environ.get("DELEGATE_DEPTH") or 0),
                "required_approvals": gates, "preview": preview}
    tasks = [new_task(run_id, resolved[t], by_id[t].get("_group")) for t in order]
    return manifest, tasks, preview


def _closure(by_id: dict, task_id: str) -> set:
    seen, stack = set(), list(by_id[task_id].get("depends_on", []))
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            stack += by_id[current].get("depends_on", [])
    return seen


def new_task(run_id: str, resolved: dict, group) -> dict:
    return {"schema_version": SCHEMA_VERSION, "task_id": resolved["id"], "run_id": run_id,
            "spec": {k: resolved.get(k) for k in ("objective", "acceptance_criteria", "profile", "role")},
            "resolved": resolved, "depends_on": resolved.get("depends_on", []), "group": group, "status": "pending",
            "blocked_reason": None, "verification": {"status": "not_run", "evidence": [], "note": None},
            "executions": [], "artifacts": [], "patch": None,
            "integration": {"status": "not_integrated", "detail": None}}


def render_preview(run_id: str, preview: dict) -> str:
    lines = [f"Run {run_id}: {preview['request']}",
             f"Risk: {preview['risk']} | mode: {preview['mode']} | max parallel: {preview['max_parallel']}", "",
             "| Task | Agent | Role / profile | Model (effort) | Runtime | Isolation | Access | After |",
             "|---|---|---|---|---|---|---|---|"]
    for t in preview["tasks"]:
        lines.append(f"| {t['id']} | {t['agent']} | {t['role']} / {t['profile']} | {t['model'] or 'default'} "
                     f"({t['effort'] or 'default'}) | {t['runtime']} | {t['isolation']} | {t['permission']} | "
                     f"{', '.join(t.get('depends_on') or []) or '-'} |")
    for t in preview["tasks"]:
        if t["verify"]["commands"]:
            lines.append(f"\nVerification for {t['id']}: " + "; ".join(f"`{c}`" for c in t["verify"]["commands"]))
    if preview["warnings"]:
        lines += ["", "Warnings:"] + [f"- {w}" for w in preview["warnings"]]
    if preview["approvals_required"]:
        lines += ["", "Needs your approval:"]
        lines += [f"- {g['gate']}: {g['why']} ({g['subject'] if g['gate'] != 'plan' else 'the plan above'})"
                  for g in preview["approvals_required"]]
    return "\n".join(lines)
