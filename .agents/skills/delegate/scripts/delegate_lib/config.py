"""Configuration loading, schema checks, and restrictive policy merging."""
from __future__ import annotations
import copy
import json
import os
import re
from pathlib import Path
from typing import Any
from .errors import ConfigurationError

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "runtime": "auto",
    "agents": {"config": {}},
    "execution": {
        "max_parallel": 3, "isolation": "worktree", "timeout_seconds": 1800,
        "termination_grace_seconds": 5, "max_output_bytes": 1_048_576,
        "max_artifact_bytes": 52_428_800, "max_run_seconds": 14_400,
        "per_agent_parallel": {},
    },
    "delegation": {
        "default_mode": "auto", "require_plan_approval": "auto",
        "require_confirmation_for_destructive_actions": True, "redundant_count": 2,
    },
    "security": {
        "environment_policy": "allowlist",
        "environment_allowlist": ["PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TEMP", "LANG", "LC_ALL", "SYSTEMROOT", "WINDIR"],
        "repository_instructions": "require_trust", "untrusted_agent_output": True,
        "require_worktree_for_modifications": True,
        "allow_unverified_agent_permissions": False,
        "herdr_opt_in": False, "redact_patterns": [],
    },
    "context": {"max_summary_chars": 12000, "max_transfer_chars": 24000, "retain_transcripts": True},
    "recursion": {"enabled": False, "max_depth": 0},
}


def _read_yaml(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore
    except ImportError:
        # JSON is a strict YAML subset; preserve a no-dependency path for JSON
        # configuration files, including JSON content stored at the default path.
        try:
            data = json.loads(raw) or {}
        except json.JSONDecodeError as exc:
            raise ConfigurationError(
                f"Configuration {path} is YAML but PyYAML is not installed. Install PyYAML 6.x or use JSON syntax."
            ) from exc
    else:
        try:
            data = yaml.safe_load(raw) or {}
        except Exception as exc:
            raise ConfigurationError(f"Cannot parse configuration {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigurationError(f"Configuration root must be a mapping: {path}")
    return data


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _validate_shape(config: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if config.get("version") != 1:
        errors.append("version must be 1")
    if config.get("runtime") not in {"auto", "headless", "herdr"}:
        errors.append("runtime must be one of auto, headless, herdr")
    agents = config.get("agents", {})
    if not isinstance(agents, dict): errors.append("agents must be a mapping")
    else:
        allow = agents.get("allow")
        if allow is not None and (not isinstance(allow, list) or not all(isinstance(x, str) and x for x in allow)):
            errors.append("agents.allow must be a list of canonical agent IDs")
        if not isinstance(agents.get("config", {}), dict): errors.append("agents.config must be a mapping")
    execution = config.get("execution", {})
    if not isinstance(execution, dict): errors.append("execution must be a mapping")
    else:
        if not isinstance(execution.get("max_parallel", 3), int) or execution.get("max_parallel", 3) < 1:
            errors.append("execution.max_parallel must be a positive integer")
        if execution.get("isolation", "worktree") not in {"worktree", "shared"}:
            errors.append("execution.isolation must be worktree or shared")
        for key in ("timeout_seconds", "termination_grace_seconds", "max_output_bytes", "max_artifact_bytes", "max_run_seconds"):
            if key in execution and (not isinstance(execution[key], int) or execution[key] < 0):
                errors.append(f"execution.{key} must be a non-negative integer")
        per_agent = execution.get("per_agent_parallel", {})
        if not isinstance(per_agent, dict):
            errors.append("execution.per_agent_parallel must be a mapping")
        elif any(not isinstance(value, int) or value < 1 for value in per_agent.values()):
            errors.append("execution.per_agent_parallel values must be positive integers")
    delegation = config.get("delegation", {})
    if not isinstance(delegation, dict): errors.append("delegation must be a mapping")
    else:
        if delegation.get("default_mode", "auto") not in {"auto", "single", "parallel", "redundant"}:
            errors.append("delegation.default_mode is invalid")
        approval = delegation.get("require_plan_approval", "auto")
        if approval not in {"always", "never", "auto"}:
            errors.append("delegation.require_plan_approval must be always, never, or auto")
        if not isinstance(delegation.get("require_confirmation_for_destructive_actions", True), bool):
            errors.append("delegation.require_confirmation_for_destructive_actions must be a boolean")
        if not isinstance(delegation.get("redundant_count", 2), int) or delegation.get("redundant_count", 2) < 2:
            errors.append("delegation.redundant_count must be an integer >= 2")
    recursion = config.get("recursion", {})
    if not isinstance(recursion, dict):
        errors.append("recursion must be a mapping")
    elif recursion.get("enabled", False):
        errors.append("recursion.enabled cannot be true because nested delegation safeguards are not implemented")
    security = config.get("security", {})
    if not isinstance(security, dict): errors.append("security must be a mapping")
    else:
        if security.get("environment_policy", "allowlist") != "allowlist":
            errors.append("security.environment_policy must remain allowlist")
        allow = security.get("environment_allowlist", [])
        if not isinstance(allow, list) or not all(isinstance(x, str) for x in allow):
            errors.append("security.environment_allowlist must be a list of variable names")
        if security.get("repository_instructions", "require_trust") not in {"require_trust", "trusted_only", "ignore"}:
            errors.append("security.repository_instructions is invalid")
        patterns = security.get("redact_patterns", [])
        if not isinstance(patterns, list) or not all(isinstance(item, str) for item in patterns):
            errors.append("security.redact_patterns must be an array of regular-expression strings")
        else:
            for pattern in patterns:
                try:
                    re.compile(pattern)
                except re.error:
                    errors.append(f"security.redact_patterns contains an invalid regex: {pattern!r}")
    return errors


def _merge_security(user: dict[str, Any], repo: dict[str, Any]) -> dict[str, Any]:
    """Repository policy may tighten but cannot weaken the user/default policy."""
    result = copy.deepcopy(user)
    result.update({k: v for k, v in repo.items() if k not in {
        "environment_allowlist", "environment_policy", "repository_instructions",
        "untrusted_agent_output", "require_worktree_for_modifications",
        "allow_unverified_agent_permissions", "herdr_opt_in",
    }})
    user_env = set(user.get("environment_allowlist", []))
    repo_env = set(repo.get("environment_allowlist", []))
    # The repository can only narrow the inherited allowlist.
    result["environment_allowlist"] = sorted(user_env.intersection(repo_env)) if repo_env else sorted(user_env)
    result["environment_policy"] = "allowlist"
    rank = {"ignore": 0, "require_trust": 1, "trusted_only": 2}
    u = user.get("repository_instructions", "require_trust")
    r = repo.get("repository_instructions", u)
    result["repository_instructions"] = r if rank.get(r, 1) >= rank.get(u, 1) else u
    result["untrusted_agent_output"] = True
    result["require_worktree_for_modifications"] = bool(user.get("require_worktree_for_modifications", True) or repo.get("require_worktree_for_modifications", False))
    result["allow_unverified_agent_permissions"] = bool(user.get("allow_unverified_agent_permissions", False) and repo.get("allow_unverified_agent_permissions", user.get("allow_unverified_agent_permissions", False)))
    # Repository configuration cannot opt the user's session into Herdr.
    result["herdr_opt_in"] = bool(user.get("herdr_opt_in", False))
    # Secret-redaction rules accumulate; the repository cannot erase trusted patterns.
    result["redact_patterns"] = sorted(set(user.get("redact_patterns", []) or []) | set(repo.get("redact_patterns", []) or []))
    return result


def _merge_execution(user: dict[str, Any], repo: dict[str, Any]) -> dict[str, Any]:
    """Repository settings may tighten, but never expand, trusted execution budgets."""
    result = copy.deepcopy(user)
    limits = ("max_parallel", "timeout_seconds", "max_output_bytes", "max_artifact_bytes", "max_run_seconds")
    for key in limits:
        if key in repo:
            user_limit = user.get(key)
            repo_limit = repo.get(key)
            if isinstance(user_limit, int) and isinstance(repo_limit, int):
                if key in {"timeout_seconds", "max_run_seconds"}:
                    # For time budgets, zero means unlimited rather than zero time.
                    result[key] = repo_limit if user_limit == 0 else (user_limit if repo_limit == 0 else min(user_limit, repo_limit))
                else:
                    result[key] = min(user_limit, repo_limit)
    # Worktree remains the default when the trusted user policy requires it.
    if user.get("isolation", "worktree") == "worktree":
        result["isolation"] = "worktree"
    else:
        result["isolation"] = repo.get("isolation", user.get("isolation", "worktree"))
    # Keep the trusted grace period: a repository cannot force more aggressive termination.
    result["termination_grace_seconds"] = user.get("termination_grace_seconds", 5)
    user_limits = user.get("per_agent_parallel", {}) or {}
    repo_limits = repo.get("per_agent_parallel", {}) or {}
    merged_agent_limits = copy.deepcopy(user_limits)
    for agent, limit in repo_limits.items():
        if agent in merged_agent_limits:
            merged_agent_limits[agent] = min(merged_agent_limits[agent], limit)
        else:
            merged_agent_limits[agent] = limit
    result["per_agent_parallel"] = merged_agent_limits
    # Preserve unrecognized future user settings and only copy compatible repo extensions.
    for key, value in repo.items():
        if key not in set(limits) | {"isolation", "termination_grace_seconds", "per_agent_parallel"}:
            result[key] = copy.deepcopy(value)
    return result


def _merge_delegation(user: dict[str, Any], repo: dict[str, Any]) -> dict[str, Any]:
    result = _deep_merge(user, repo)
    approval_rank = {"never": 0, "auto": 1, "always": 2}
    user_approval = user.get("require_plan_approval", "auto")
    repo_approval = repo.get("require_plan_approval", user_approval)
    result["require_plan_approval"] = max((user_approval, repo_approval), key=lambda item: approval_rank[item])
    result["require_confirmation_for_destructive_actions"] = bool(
        user.get("require_confirmation_for_destructive_actions", True)
        or repo.get("require_confirmation_for_destructive_actions", False)
    )
    # This is an upper bound on redundant work, so repository config may only reduce it.
    result["redundant_count"] = min(user.get("redundant_count", 2), repo.get("redundant_count", user.get("redundant_count", 2)))
    return result


def _merge_context(user: dict[str, Any], repo: dict[str, Any]) -> dict[str, Any]:
    result = _deep_merge(user, repo)
    for key in ("max_summary_chars", "max_transfer_chars"):
        if key in user and key in repo and isinstance(user[key], int) and isinstance(repo[key], int):
            result[key] = min(user[key], repo[key])
    # A repository may request less retention, never more than a trusted user setting permits.
    result["retain_transcripts"] = bool(user.get("retain_transcripts", True) and repo.get("retain_transcripts", True))
    return result


def find_project_root(start: Path | None = None) -> Path:
    explicit = os.environ.get("DELEGATE_PROJECT_ROOT")
    if explicit:
        return Path(explicit).expanduser().resolve()
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".agents" / "delegate.yaml").exists() or (candidate / ".git").exists():
            return candidate
    return current


def load_config(project_root: Path | None = None, config_path: Path | None = None, user_config_path: Path | None = None) -> tuple[dict[str, Any], list[str]]:
    root = (project_root or find_project_root()).resolve()
    user_path = user_config_path or Path.home() / ".config" / "delegate" / "config.yaml"
    user = copy.deepcopy(DEFAULT_CONFIG)
    if user_path.exists():
        user = _deep_merge(user, _read_yaml(user_path))
    path = config_path or root / ".agents" / "delegate.yaml"
    repo: dict[str, Any] = {}
    warnings: list[str] = []
    if path.exists():
        repo = _read_yaml(path)
        errors = _validate_shape(_deep_merge(DEFAULT_CONFIG, repo))
        if errors:
            raise ConfigurationError("Invalid repository configuration: " + "; ".join(errors))
    merged = _deep_merge(user, repo)
    merged["execution"] = _merge_execution(user.get("execution", {}), repo.get("execution", {}))
    merged["delegation"] = _merge_delegation(user.get("delegation", {}), repo.get("delegation", {}))
    merged["context"] = _merge_context(user.get("context", {}), repo.get("context", {}))
    merged["security"] = _merge_security(user.get("security", {}), repo.get("security", {}))
    user_allow = user.get("agents", {}).get("allow")
    repo_allow = repo.get("agents", {}).get("allow")
    if user_allow is not None:
        merged.setdefault("agents", {})["allow"] = sorted(set(user_allow).intersection(repo_allow if repo_allow is not None else user_allow))
    # Only user-level configuration may opt into or define Herdr command mappings.
    merged["_trusted_runtime_config"] = user.get("runtimes", {})
    merged["_trusted_agent_config"] = user.get("agents", {}).get("config", {})
    merged["_trusted_agent_allow"] = user.get("agents", {}).get("allow")
    merged["_repo_agent_allow"] = repo.get("agents", {}).get("allow")
    merged["_has_repo_agent_allow"] = repo.get("agents", {}).get("allow") is not None
    merged["_user_runtime_preference"] = user.get("runtime") if "runtime" in user else None
    merged["_meta"] = {
        "project_root": str(root), "config_path": str(path) if path.exists() else None,
        "user_config_path": str(user_path) if user_path.exists() else None,
        "repository_config_trusted": False,
    }
    errors = _validate_shape(merged)
    if errors:
        raise ConfigurationError("Invalid effective configuration: " + "; ".join(errors))
    if "allow" not in merged.get("agents", {}):
        warnings.append("No agent allowlist configured: default discovery applies; discovered agents still require authorization policy")
    return merged, warnings


def validate_model_effort(agent_id: str, config: dict[str, Any], model: str | None, effort: str | None, capabilities: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validate requested model and effort against config plus observed CLI flags."""
    reasons: list[str] = []
    agent_cfg = config.get("agents", {}).get("config", {}).get(agent_id, {})
    configured_models = agent_cfg.get("models")
    fixed_model = agent_cfg.get("model")
    fixed_effort = agent_cfg.get("effort")
    chosen_model = model or fixed_model
    chosen_effort = effort or fixed_effort
    if model and fixed_model and model != fixed_model:
        reasons.append(f"Requested model {model!r} conflicts with fixed model {fixed_model!r}")
    if effort and fixed_effort and effort != fixed_effort:
        reasons.append(f"Requested effort {effort!r} conflicts with fixed effort {fixed_effort!r}")
    if configured_models is not None:
        if not isinstance(configured_models, list):
            reasons.append("Configured models must be a list")
        else:
            matching = next((x for x in configured_models if isinstance(x, dict) and x.get("name") == chosen_model), None)
            if chosen_model and matching is None:
                reasons.append(f"Model {chosen_model!r} is not in the agent model allowlist")
            if chosen_effort and matching is not None and chosen_effort not in matching.get("efforts", []):
                reasons.append(f"Effort {chosen_effort!r} is not allowed for model {chosen_model!r}")
    if chosen_model and capabilities.get("model_selection") != "supported":
        reasons.append(f"Agent {agent_id} model-selection capability is {capabilities.get('model_selection', 'unknown')}")
    if chosen_effort:
        if capabilities.get("effort_selection") != "supported":
            reasons.append(f"Agent {agent_id} effort-selection capability is {capabilities.get('effort_selection', 'unknown')}")
        else:
            observed = capabilities.get("effort_values")
            mapping = agent_cfg.get("effort_mapping", {})
            provider_value = mapping.get(chosen_effort, chosen_effort)
            if observed and provider_value not in observed:
                reasons.append(f"Effort {chosen_effort!r} is not present in the CLI's observed accepted values")
            elif observed is None:
                reasons.append("CLI accepted effort values are unknown; requested effort cannot be validated")
    return not reasons, reasons
