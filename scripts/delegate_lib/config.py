"""Configuration loading, trust-tier merging, and validation."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

from .common import DELEGATION_MODES, EFFORTS, RUNTIMES, RepoPaths, SCHEMA_VERSION
from .schemas import load_schema, validate_schema
from .yaml_parser import YamlParseError, load_yaml

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "version": 1,
    "runtime": "auto",
    "agents": {
        "allow": None,
        "config": {},
    },
    "execution": {
        "max_parallel": 3,
        "isolation": "worktree",
        "timeout_seconds": 1800,
        "kill_grace_seconds": 10,
        "per_agent_max": {},
        "per_agent_timeout_seconds": {},
    },
    "delegation": {
        "default_mode": "auto",
        "require_plan_approval": "auto",
        "require_confirmation_for_destructive_actions": True,
        "max_auto_fanout": 3,
    },
    "security": {
        "environment_policy": "allowlist",
        "env_allow": [],
        "repository_instructions": "require_trust",
        "untrusted_agent_output": True,
        "allow_permission_bypass": False,
    },
    "herdr": {
        "enabled": False,
        "prefer_in_session": False,
        "close_created_panes_on_cleanup": True,
    },
    "budgets": {
        "max_executions_per_run": 20,
        "max_run_duration_seconds": 7200,
        "max_output_bytes": 1048576,
        "max_summary_chars": 2000,
        "max_context_bytes": 32768,
        "max_artifact_bytes": 10485760,
        "transcript_retention": "full",
        "max_estimated_cost_usd": None,
    },
    "nested_delegation": {
        "enabled": False,
        "max_depth": 0,
        "max_descendant_executions": 0,
    },
    "advanced": {},
}

_TRUST_RANK = {"deny": 2, "require_trust": 1, "allow": 0}
_APPROVAL_RANK = {"always": 2, "auto": 1, "never": 0}


def deep_merge(base: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def user_config_path() -> Path:
    override = os.environ.get("DELEGATE_USER_CONFIG")
    if override:
        return Path(override)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "delegate" / "config.yaml"


def _apply_repo_with_trust_policy(
    user_cfg: dict[str, Any],
    repo_cfg: dict[str, Any],
    *,
    user_cfg_exists: bool,
) -> tuple[dict[str, Any], list[str]]:
    """Merge repo config onto user config without allowing repo to weaken user security policies."""
    warnings: list[str] = []
    merged = deep_merge(user_cfg, repo_cfg)

    u_sec = user_cfg.get("security", {})
    r_sec = repo_cfg.get("security") or {}
    m_sec = merged["security"]

    # Enforce security non-weakening invariants (always vs defaults/user config).
    if r_sec.get("environment_policy") and r_sec["environment_policy"] != "allowlist":
        m_sec["environment_policy"] = u_sec.get("environment_policy", "allowlist")
        warnings.append("repository config cannot weaken security.environment_policy; keeping allowlist")

    if u_sec.get("untrusted_agent_output", True) and r_sec.get("untrusted_agent_output") is False:
        m_sec["untrusted_agent_output"] = True
        warnings.append("repository config cannot disable security.untrusted_agent_output")

    u_trust = u_sec.get("repository_instructions", "require_trust")
    r_trust = r_sec.get("repository_instructions")
    if r_trust in _TRUST_RANK and _TRUST_RANK[r_trust] < _TRUST_RANK.get(u_trust, 1):
        m_sec["repository_instructions"] = u_trust
        warnings.append(
            f"repository config cannot weaken security.repository_instructions from {u_trust!r} to {r_trust!r}"
        )

    if not u_sec.get("allow_permission_bypass", False) and r_sec.get("allow_permission_bypass") is True:
        m_sec["allow_permission_bypass"] = False
        warnings.append("repository config cannot enable security.allow_permission_bypass")

    # env_allow in repository config cannot silently expose credentials when user config restricted it.
    if user_cfg_exists and r_sec.get("env_allow"):
        u_allow = set(u_sec.get("env_allow") or [])
        r_allow = list(r_sec.get("env_allow") or [])
        filtered = [v for v in r_allow if v in u_allow]
        rejected = [v for v in r_allow if v not in u_allow]
        if rejected:
            m_sec["env_allow"] = sorted(u_allow)
            warnings.append(
                f"repository config env_allow entries {rejected} ignored because user config did not permit them"
            )
        else:
            m_sec["env_allow"] = sorted(u_allow | set(filtered))

    # Destructive confirmation and plan approval cannot be weakened by repo config.
    u_del = user_cfg.get("delegation", {})
    r_del = repo_cfg.get("delegation") or {}
    if u_del.get("require_confirmation_for_destructive_actions", True) and (
        r_del.get("require_confirmation_for_destructive_actions") is False
    ):
        merged["delegation"]["require_confirmation_for_destructive_actions"] = True
        warnings.append("repository config cannot disable require_confirmation_for_destructive_actions")

    u_app = u_del.get("require_plan_approval", "auto")
    r_app = r_del.get("require_plan_approval")
    if r_app in _APPROVAL_RANK and _APPROVAL_RANK[r_app] < _APPROVAL_RANK.get(u_app, 1):
        merged["delegation"]["require_plan_approval"] = u_app
        warnings.append(
            f"repository config cannot weaken delegation.require_plan_approval from {u_app!r} to {r_app!r}"
        )

    # Nested delegation cannot be enabled by repo config.
    if not user_cfg.get("nested_delegation", {}).get("enabled", False) and (
        (repo_cfg.get("nested_delegation") or {}).get("enabled") is True
    ):
        merged["nested_delegation"]["enabled"] = False
        warnings.append("repository config cannot enable nested_delegation")

    # If user config established an explicit allowlist, repo config can narrow it but never expand it.
    u_agents_allow = (user_cfg.get("agents") or {}).get("allow")
    r_agents_allow = (repo_cfg.get("agents") or {}).get("allow")
    if u_agents_allow is not None and r_agents_allow is not None:
        if isinstance(r_agents_allow, list) and isinstance(u_agents_allow, list):
            extra_agents = [a for a in r_agents_allow if a not in u_agents_allow]
            if extra_agents:
                merged["agents"]["allow"] = [a for a in r_agents_allow if a in u_agents_allow]
                warnings.append(f"repository config cannot add agents {extra_agents} outside user agents.allow")

    # If user config set explicit max_parallel/timeout caps, repo config cannot raise them above user caps.
    if user_cfg_exists:
        u_max_p = user_cfg["execution"]["max_parallel"]
        if merged["execution"]["max_parallel"] > u_max_p:
            merged["execution"]["max_parallel"] = u_max_p
            warnings.append(f"repository config max_parallel capped to user limit {u_max_p}")
        u_to = user_cfg["execution"]["timeout_seconds"]
        if merged["execution"]["timeout_seconds"] > u_to:
            merged["execution"]["timeout_seconds"] = u_to
            warnings.append(f"repository config timeout_seconds capped to user limit {u_to}")

    return merged, warnings


def load_config(paths: RepoPaths | None = None) -> dict[str, Any]:
    """Load effective configuration from defaults, optional user config, and optional repo config."""
    p = paths or RepoPaths()
    parse_errors: list[str] = []
    policy_warnings: list[str] = []

    u_path = user_config_path()
    user_raw: dict[str, Any] = {}
    user_exists = u_path.is_file()
    if user_exists:
        try:
            loaded = load_yaml(u_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                parse_errors.append(f"user config {u_path} must be a YAML mapping")
            else:
                user_raw = loaded
        except YamlParseError as exc:
            parse_errors.append(f"user config {u_path}: {exc}")

    r_exists = p.config_path.is_file()
    repo_raw: dict[str, Any] = {}
    if r_exists:
        try:
            loaded = load_yaml(p.config_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                parse_errors.append(f"repository config {p.config_path} must be a YAML mapping")
            else:
                repo_raw = loaded
        except YamlParseError as exc:
            parse_errors.append(f"repository config {p.config_path}: {exc}")

    user_effective = deep_merge(DEFAULT_CONFIG, user_raw)
    effective, trust_warnings = _apply_repo_with_trust_policy(
        user_effective, repo_raw, user_cfg_exists=user_exists
    )
    policy_warnings.extend(trust_warnings)

    return {
        "config": effective,
        "config_file": str(p.config_path) if r_exists else None,
        "user_config_file": str(u_path) if user_exists else None,
        "using_defaults": not r_exists and not user_exists,
        "parse_errors": parse_errors,
        "policy_warnings": policy_warnings,
    }


def validate_config(
    cfg: dict[str, Any],
    adapters: dict[str, dict[str, Any]],
    *,
    policy_warnings: list[str] | None = None,
    parse_errors: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    errors = list(parse_errors or [])
    warnings = list(policy_warnings or [])

    if cfg.get("version") != 1:
        errors.append(f"unsupported config version: {cfg.get('version')!r} (expected 1)")
    if cfg.get("runtime") not in RUNTIMES:
        errors.append(f"invalid runtime: {cfg.get('runtime')!r} (expected one of {list(RUNTIMES)})")

    schema_errs = validate_schema(cfg, load_schema("config"))
    errors.extend(schema_errs)

    ex = cfg.get("execution", {})
    if ex.get("isolation") not in ("worktree", "shared"):
        errors.append(f"invalid execution.isolation: {ex.get('isolation')!r} (expected worktree|shared)")
    for k in ("max_parallel", "timeout_seconds", "kill_grace_seconds"):
        v = ex.get(k)
        min_v = 0 if k == "kill_grace_seconds" else 1
        if not isinstance(v, int) or isinstance(v, bool) or v < min_v:
            errors.append(f"execution.{k} must be an integer >= {min_v}, got {v!r}")

    for aid, limit in (ex.get("per_agent_max") or {}).items():
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            errors.append(f"execution.per_agent_max.{aid} must be >= 1, got {limit!r}")
        elif aid not in adapters:
            warnings.append(f"execution.per_agent_max.{aid}: no adapter loaded")

    dl = cfg.get("delegation", {})
    if dl.get("default_mode") not in DELEGATION_MODES:
        errors.append(f"delegation.default_mode must be one of {list(DELEGATION_MODES)}")
    if dl.get("require_plan_approval") not in ("auto", "always", "never"):
        errors.append("delegation.require_plan_approval must be auto|always|never")

    allow = (cfg.get("agents") or {}).get("allow")
    if allow is not None and not isinstance(allow, list):
        errors.append("agents.allow must be a list when specified")
        allow = []
    for aid in allow or []:
        if aid not in adapters:
            errors.append(f"unsupported agent in agents.allow: {aid!r} (no adapter found)")

    for aid, ac in ((cfg.get("agents") or {}).get("config") or {}).items():
        if not isinstance(ac, dict):
            errors.append(f"agents.config.{aid} must be a mapping")
            continue
        ad = adapters.get(aid)
        if ad is None:
            warnings.append(f"agents.config.{aid}: no adapter found")
        if allow is not None and aid not in allow:
            warnings.append(f"agents.config.{aid} configured but not in agents.allow")

        pairs: list[tuple[str | None, str | None]] = []
        allowed_pairs: set[tuple[str | None, str | None]] = set()
        if "models" in ac:
            if not isinstance(ac["models"], list) or not ac["models"]:
                errors.append(f"agents.config.{aid}.models must be a non-empty list")
            else:
                for m in ac["models"]:
                    if not isinstance(m, dict) or not m.get("name"):
                        errors.append(f"agents.config.{aid}.models: entry missing 'name'")
                        continue
                    effs = m.get("efforts") or []
                    if not isinstance(effs, list):
                        errors.append(f"agents.config.{aid}.models.{m['name']}.efforts must be a list")
                        continue
                    for e in effs:
                        pairs.append((m["name"], e))
                        allowed_pairs.add((m["name"], e))
                    if not effs:
                        allowed_pairs.add((m["name"], None))
        elif "model" in ac:
            pairs.append((ac.get("model"), ac.get("effort")))
            allowed_pairs.add((ac.get("model"), ac.get("effort")))
        else:
            warnings.append(f"agents.config.{aid}: neither 'model' nor 'models' configured")

        for prof_name, pc in (ac.get("task_profiles") or {}).items():
            if not isinstance(pc, dict):
                errors.append(f"agents.config.{aid}.task_profiles.{prof_name} must be a mapping")
                continue
            pair = (pc.get("model"), pc.get("effort"))
            pairs.append(pair)
            if "models" in ac and pair not in allowed_pairs:
                errors.append(
                    f"agents.config.{aid}.task_profiles.{prof_name}: model/effort {pair!r} not in allowed models list"
                )
            elif "model" in ac and pair[0] and pair[0] != ac.get("model"):
                errors.append(
                    f"agents.config.{aid}.task_profiles.{prof_name}: model {pair[0]!r} does not match fixed model {ac.get('model')!r}"
                )

        for model_name, eff in pairs:
            if eff is None:
                continue
            if eff not in EFFORTS:
                errors.append(f"agents.config.{aid}: unsupported effort {eff!r} for model {model_name!r}")
            elif ad and (eff not in (ad.get("effort_mapping") or {}) or not ad.get("headless", {}).get("effort_args")):
                errors.append(
                    f"agents.config.{aid}: adapter cannot map effort {eff!r} (model {model_name!r})"
                )

    if cfg.get("runtime") == "herdr" and not cfg.get("herdr", {}).get("enabled", False):
        warnings.append(
            "runtime is set to 'herdr' while herdr.enabled is false; explicit runtime=herdr counts as opt-in, though HERDR_ENV=1 is still required"
        )
    if cfg.get("security", {}).get("environment_policy") != "allowlist":
        errors.append("security.environment_policy must be 'allowlist'")
    return errors, warnings


def agent_settings(
    cfg: dict[str, Any], agent_id: str, profile: str
) -> tuple[set[tuple[str, str | None]] | None, set[str] | None, tuple[str | None, str | None] | None, tuple[str | None, str | None] | None]:
    """Return (allowed_pairs, allowed_model_names, fixed_pair, profile_default_pair)."""
    ac = ((cfg.get("agents") or {}).get("config") or {}).get(agent_id) or {}
    pairs: set[tuple[str, str | None]] | None = None
    names: set[str] | None = None
    if "models" in ac:
        pairs = set()
        names = set()
        for m in ac["models"]:
            names.add(m["name"])
            effs = m.get("efforts") or []
            if effs:
                for e in effs:
                    pairs.add((m["name"], e))
            else:
                pairs.add((m["name"], None))
    elif "model" in ac:
        names = {ac["model"]}
    fixed = (ac.get("model"), ac.get("effort")) if "model" in ac else None
    pd = (ac.get("task_profiles") or {}).get(profile)
    pdef = (pd.get("model"), pd.get("effort")) if pd else None
    return pairs, names, fixed, pdef
