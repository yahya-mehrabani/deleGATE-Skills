"""Configuration loading, layering, and validation.

Layering (spec 14.4, 18.1):
  1. built-in defaults (trusted)
  2. user-level configuration   ~/.delegate/config.yaml  (trusted)
  3. repository configuration   .agents/delegate.yaml    (untrusted; may only
     customize operational behavior inside policy boundaries)

Security-critical keys use "strictest value wins" merging so repository
configuration can never weaken mandatory user-level restrictions.
"""

import json
import os

from . import vocabulary as V
from .errors import ValidationError
from . import yamlmini

DEFAULT_CONFIG = {
    "version": V.CONFIG_VERSION,
    "runtime": "auto",
    "agents": {
        # No allowlist -> Default Discovery. Authorization still applies.
        "allow": None,
        "config": {},
        "max_concurrency": {},
    },
    "execution": {
        "max_parallel": 3,
        "isolation": "worktree",
        "timeout_seconds": 1800,
        "termination_grace_seconds": 10,
        "poll_interval_seconds": 2,
    },
    "delegation": {
        "default_mode": "auto",
        "require_plan_approval": "auto",
        "require_confirmation_for_destructive_actions": True,
        "nested": {"enabled": False, "max_depth": 0},
    },
    "security": {
        "environment_policy": "allowlist",
        "environment_allowlist": [],
        "repository_instructions": "require_trust",
        "untrusted_agent_output": True,
        "allow_user_level_paths": ["~/.delegate"],
    },
    "verification": {
        "require_independent": True,
        "default_profiles": ["implementation", "bug_fix", "refactoring"],
    },
    "limits": {
        "max_output_bytes": 1048576,
        "max_artifact_bytes": 52428800,
        "transcript_retention": "artifact",
        "max_run_seconds": 0,
        "cost_budget": None,
    },
}

# Strictest-wins semantics for security keys. For booleans of the form
# "enable protection", the strictest value is True. For enum policies, the
# first element of the tuple is the strictest value.
_STRICTEST_BOOL_KEYS = {
    ("security", "untrusted_agent_output"),
    ("delegation", "require_confirmation_for_destructive_actions"),
    ("verification", "require_independent"),
}
_STRICTEST_ENUM = {
    ("security", "repository_instructions"): ("require_trust", "allow"),
    ("security", "environment_policy"): ("allowlist",),
}

# Keys a repository-level configuration file may set at all. Everything else
# from the repository layer is ignored with a warning: user-level (trusted)
# configuration is authoritative. This is the allowlisted repo-config schema
# recommended by the consolidation assessment: a repository must never grant
# agent authorization (agents.allow), opt into Herdr (runtimes.*), change the
# runtime, weaken approval policy, enable nested delegation, or raise limits.
_REPO_ALLOWED_KEYS = {
    ("runtime",),                       # guarded: repo may select auto|headless, never herdr
    ("agents", "config"),
    ("execution", "max_parallel"),      # numeric: repo may only lower
    ("execution", "timeout_seconds"),   # numeric: repo may only lower
    ("execution", "isolation"),         # enum: repo may only tighten (shared -> worktree)
    ("execution", "poll_interval_seconds"),
    ("verification", "default_profiles"),
}
_REPO_RUNTIME_VALUES = ("auto", "headless")  # herdr opt-in is user-level only
_REPO_NUMERIC_KEYS = {
    ("execution", "max_parallel"),
    ("execution", "timeout_seconds"),
    ("execution", "poll_interval_seconds"),
}
_REPO_ENUM_ORDER = {
    ("execution", "isolation"): ("worktree", "shared"),  # first = strictest
}


def _rank_of(order, value):
    try:
        return order.index(value)
    except (ValueError, TypeError):
        return len(order)


def _strictest(path, current, override):
    """Return the strictest of two values for a security-critical key.

    For boolean protection flags, True wins. For ordered enums, the value
    earlier in the order (stricter) wins — previously this function had a bug
    that always returned `current`, which silently ignored legitimate repo/user
    tightening; it now correctly clamps to the strictest value.
    """
    if path in _STRICTEST_BOOL_KEYS:
        return bool(current) or bool(override)
    if path in _STRICTEST_ENUM:
        order = _STRICTEST_ENUM[path]
        return current if _rank_of(order, current) <= _rank_of(order, override) else override
    return override


def merge_layered(defaults, user_cfg, repo_cfg, *, repo_warnings=None):
    """Merge configuration layers, enforcing the security floor.

    Repository-level values for security-critical keys are clamped to the
    strictest permitted setting rather than accepted verbatim. Repository
    configuration may only set keys in ``_REPO_ALLOWED_KEYS``; anything else
    it attempts is ignored and (when ``repo_warnings`` is a list) reported.
    Numeric values from the repository may only lower a limit; enum values
    may only tighten it.
    """
    cfg = json.loads(json.dumps(defaults))
    for layer, is_repo in ((user_cfg, False), (repo_cfg, True)):
        if not layer:
            continue
        _apply_layer(cfg, layer, (), is_repo, repo_warnings)
    return cfg


def _apply_layer(base, over, path, is_repo, repo_warnings):
    """Merge one configuration layer into ``base`` recursively."""
    for key, value in over.items():
        here = path + (key,)
        current = base.get(key)
        descending = (isinstance(value, dict) and isinstance(current, dict)
                      and here not in _STRICTEST_BOOL_KEYS
                      and here not in _STRICTEST_ENUM)
        if descending:
            if is_repo and here in _REPO_ALLOWED_KEYS:
                # Allowed subtree (e.g. agents.config): apply freely below it.
                _apply_layer(base[key], value, here, False, repo_warnings)
            else:
                _apply_layer(base[key], value, here, is_repo, repo_warnings)
            continue
        if not is_repo:
            base[key] = value
            continue
        # Repository layer: enforce the policy floor.
        if here in _STRICTEST_BOOL_KEYS or here in _STRICTEST_ENUM:
            base[key] = _strictest(here, current, value)
        elif here in _REPO_NUMERIC_KEYS:
            base[key] = _repo_numeric_strictest(here, current, value)
        elif here in _REPO_ENUM_ORDER:
            order = _REPO_ENUM_ORDER[here]
            if _rank_of(order, current) <= _rank_of(order, value):
                base[key] = current
            else:
                base[key] = value
        elif here == ("runtime",):
            if value in _REPO_RUNTIME_VALUES:
                base[key] = value
            elif repo_warnings is not None:
                repo_warnings.append(
                    "repository config ignored for %s: %r (Herdr opt-in is "
                    "user-level only; repositories may select auto or headless)"
                    % (".".join(here), value))
        elif here in _REPO_ALLOWED_KEYS:
            base[key] = value
        else:
            if repo_warnings is not None:
                repo_warnings.append(
                    "repository config ignored for protected key %s "
                    "(user-level configuration is authoritative)"
                    % ".".join(here)
                )


def _repo_numeric_strictest(path, current, override):
    """Repository numeric overrides may only lower (tighten) a limit."""
    if isinstance(override, bool):
        return current
    try:
        override_num = int(override)
    except (TypeError, ValueError):
        return current
    if override_num < 1:
        return current
    if not isinstance(current, int) or isinstance(current, bool):
        return override_num
    return min(current, override_num)


def _read_layer(path, errors, warnings, layer_name):
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        errors.append("%s config unreadable: %s" % (layer_name, exc))
        return None
    if path.endswith(".json"):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            errors.append("%s config is not valid JSON: %s" % (layer_name, exc))
            return None
    try:
        return yamlmini.loads(text)
    except ValidationError as exc:
        errors.append("%s config parse error: %s" % (layer_name, exc.message))
        return None


def config_paths(repo_root):
    return {
        "user": os.path.join(os.path.expanduser("~"), ".delegate", "config.yaml"),
        "repo": os.path.join(repo_root, ".agents", "delegate.yaml"),
        "repo_json": os.path.join(repo_root, ".agents", "delegate.json"),
    }


def load_config(repo_root, explicit_path=None):
    """Load and validate configuration. Returns (config, diagnostics).

    Diagnostics is a dict with `errors` (fatal) and `warnings` lists.
    Raises ValidationError only for structural problems in this function.
    """
    errors, warnings, sources = [], [], {}
    user_path = os.path.join(os.path.expanduser("~"), ".delegate", "config.yaml")
    if explicit_path:
        repo_cfg = _read_layer(explicit_path, errors, warnings, "explicit")
        sources["explicit"] = explicit_path
        user_cfg = _read_layer(user_path, errors, warnings, "user")
        sources["user"] = user_path if os.path.isfile(user_path) else None
    else:
        user_cfg = _read_layer(user_path, errors, warnings, "user")
        sources["user"] = user_path if os.path.isfile(user_path) else None
        repo_yaml = os.path.join(repo_root, ".agents", "delegate.yaml")
        repo_json = os.path.join(repo_root, ".agents", "delegate.json")
        if os.path.isfile(repo_yaml):
            repo_cfg = _read_layer(repo_yaml, errors, warnings, "repository")
            sources["repo"] = repo_yaml
        elif os.path.isfile(repo_json):
            repo_cfg = _read_layer(repo_json, errors, warnings, "repository")
            sources["repo"] = repo_json
        else:
            repo_cfg = None
            sources["repo"] = None
    if errors:
        return None, {"errors": errors, "warnings": warnings, "sources": sources}
    cfg = merge_layered(DEFAULT_CONFIG, user_cfg, repo_cfg, repo_warnings=warnings)
    cfg["_sources"] = {k: v for k, v in sources.items() if v}
    err2, warn2 = validate_config(cfg)
    errors.extend(err2)
    warnings.extend(warn2)
    # Invalid values are errors regardless of which layer supplied them;
    # valid-but-protected repository values are ignored with a warning (see
    # merge_layered). The user layer is applied verbatim, so its invalid
    # values already surface through the merged config; the repository layer
    # needs explicit validation because the floor may mask its values.
    for layer_name, layer in (("repository", repo_cfg),) if not explicit_path else \
            (("explicit", repo_cfg),):
        if not layer:
            continue
        frame = merge_layered(DEFAULT_CONFIG, layer, None)
        layer_errors, _ = validate_config(frame, structural=True)
        for message in layer_errors:
            errors.append("%s layer: %s" % (layer_name, message))
    if errors:
        return None, {"errors": errors, "warnings": warnings, "sources": sources}
    return cfg, {"errors": errors, "warnings": warnings, "sources": sources}


def _require_enum(cfg, section, key, allowed, errors):
    value = (cfg.get(section) or {}).get(key)
    if value is not None and value not in allowed:
        errors.append(
            "%s.%s: invalid value %r (expected one of %s)"
            % (section, key, value, ", ".join(allowed))
        )


def _validate_agents(cfg, errors, warnings):
    agents = cfg.get("agents") or {}
    allow = agents.get("allow")
    if allow is not None and not isinstance(allow, list):
        errors.append("agents.allow: must be a list of agent IDs")
        allow = None
    if allow:
        for agent_id in allow:
            if agent_id not in V.KNOWN_AGENT_IDS:
                errors.append(
                    "agents.allow: unsupported agent %r (supported: %s)"
                    % (agent_id, ", ".join(V.KNOWN_AGENT_IDS))
                )
    config = agents.get("config") or {}
    if not isinstance(config, dict):
        errors.append("agents.config: must be a mapping of agent ID to settings")
        config = {}
    for agent_id, acfg in config.items():
        if agent_id not in V.KNOWN_AGENT_IDS:
            errors.append("agents.config: unsupported agent %r" % agent_id)
            continue
        if not isinstance(acfg, dict):
            errors.append("agents.config.%s: must be a mapping" % agent_id)
            continue
        _validate_agent_models(agent_id, acfg, errors, warnings)


def _validate_agent_models(agent_id, acfg, errors, warnings):
    """Validate Fixed and Flexible model configuration (spec 8.1-8.4)."""
    if "models" in acfg and ("model" in acfg or "effort" in acfg):
        errors.append(
            "agents.config.%s: cannot combine fixed 'model'/'effort' with flexible 'models'"
            % agent_id
        )
    models = acfg.get("models")
    if models is not None:
        if not isinstance(models, list) or not models:
            errors.append("agents.config.%s.models: must be a non-empty list" % agent_id)
            models = []
        seen_names = set()
        for entry in models:
            if not isinstance(entry, dict) or "name" not in entry:
                errors.append("agents.config.%s.models: entries need a 'name'" % agent_id)
                continue
            name = entry["name"]
            if name in seen_names:
                errors.append("agents.config.%s.models: duplicate model %r" % (agent_id, name))
            seen_names.add(name)
            efforts = entry.get("efforts")
            if efforts is None:
                errors.append(
                    "agents.config.%s.models.%s: per-model effort list is required "
                    "(a global effort list must not be interpreted as per-model)"
                    % (agent_id, name)
                )
                continue
            if not isinstance(efforts, list) or not efforts:
                errors.append(
                    "agents.config.%s.models.%s.efforts: must be a non-empty list"
                    % (agent_id, name)
                )
                continue
            for effort in efforts:
                if effort not in V.EFFORTS:
                    errors.append(
                        "agents.config.%s.models.%s.efforts: %r is not a canonical effort (%s)"
                        % (agent_id, name, effort, ", ".join(V.EFFORTS))
                    )
            if len(set(efforts)) != len(efforts):
                warnings.append(
                    "agents.config.%s.models.%s.efforts: duplicate effort entries" % (agent_id, name)
                )
    fixed_model = acfg.get("model")
    if fixed_model is not None and not isinstance(fixed_model, str):
        errors.append("agents.config.%s.model: must be a string" % agent_id)
    fixed_effort = acfg.get("effort")
    if fixed_effort is not None:
        if fixed_effort not in V.EFFORTS:
            errors.append(
                "agents.config.%s.effort: %r is not a canonical effort (%s)"
                % (agent_id, fixed_effort, ", ".join(V.EFFORTS))
            )
        if fixed_model is None:
            warnings.append(
                "agents.config.%s.effort without 'model' applies to the agent default model"
                % agent_id
            )
    profiles = acfg.get("task_profiles") or {}
    if not isinstance(profiles, dict):
        errors.append("agents.config.%s.task_profiles: must be a mapping" % agent_id)
        profiles = {}
    for pname, pcfg in profiles.items():
        if not isinstance(pcfg, dict):
            errors.append("agents.config.%s.task_profiles.%s: must be a mapping" % (agent_id, pname))
            continue
        pmodel = pcfg.get("model")
        peffort = pcfg.get("effort")
        if models:
            model_entry = next((m for m in models if m.get("name") == pmodel), None)
            if pmodel is not None and model_entry is None:
                errors.append(
                    "agents.config.%s.task_profiles.%s: model %r is not in the flexible allowlist"
                    % (agent_id, pname, pmodel)
                )
            elif pmodel is not None and peffort is not None:
                if peffort not in (model_entry.get("efforts") or []):
                    errors.append(
                        "agents.config.%s.task_profiles.%s: effort %r is not permitted for model %r"
                        % (agent_id, pname, peffort, pmodel)
                    )
        if peffort is not None and peffort not in V.EFFORTS:
            errors.append(
                "agents.config.%s.task_profiles.%s.effort: %r is not canonical"
                % (agent_id, pname, peffort)
            )


def validate_config(cfg, *, structural=False):
    """Validate a configuration. Returns (errors, warnings).

    Default (floor) mode checks that the config satisfies the mandatory
    policy floor — used on the effective merged configuration.

    structural=True checks only type/shape/vocabulary validity and ignores
    floor-strength rules. It is used to validate raw configuration layers:
    a malformed value (unknown agent, bad runtime, negative limit) is an
    error in any layer, while a well-formed value that is weaker than the
    floor is ignored with a warning when it comes from an untrusted layer.
    """
    errors, warnings = [], []
    if cfg.get("version") != V.CONFIG_VERSION:
        errors.append("version: unsupported config version %r (expected %s)" % (cfg.get("version"), V.CONFIG_VERSION))
    runtime = cfg.get("runtime")
    if runtime not in V.RUNTIMES:
        errors.append("runtime: invalid value %r (expected one of %s)" % (runtime, ", ".join(V.RUNTIMES)))
    _validate_agents(cfg, errors, warnings)
    execution = cfg.get("execution") or {}
    max_parallel = execution.get("max_parallel")
    if not isinstance(max_parallel, int) or isinstance(max_parallel, bool) or max_parallel < 1:
        errors.append("execution.max_parallel: must be a positive integer")
    if execution.get("isolation") not in ("worktree", "shared"):
        errors.append("execution.isolation: invalid value %r (expected 'worktree' or 'shared')" % execution.get("isolation"))
    timeout = execution.get("timeout_seconds")
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0:
        errors.append("execution.timeout_seconds: must be a positive integer")
    grace = execution.get("termination_grace_seconds", 10)
    if not isinstance(grace, int) or isinstance(grace, bool) or grace < 0:
        errors.append("execution.termination_grace_seconds: must be a non-negative integer")
    _require_enum(cfg, "execution", "isolation", ("worktree", "shared"), errors)
    delegation = cfg.get("delegation") or {}
    if delegation.get("default_mode") not in ("auto", "single", "parallel", "redundant"):
        errors.append("delegation.default_mode: invalid value %r" % delegation.get("default_mode"))
    if delegation.get("require_plan_approval") not in ("auto", "always", "never"):
        errors.append("delegation.require_plan_approval: invalid value %r (expected auto|always|never)" % delegation.get("require_plan_approval"))
    nested = delegation.get("nested") or {}
    if not isinstance(nested, dict):
        errors.append("delegation.nested: must be a mapping")
    elif nested.get("enabled") and (not isinstance(nested.get("max_depth"), int) or nested.get("max_depth", 0) < 1):
        errors.append("delegation.nested.max_depth: must be a positive integer when nested delegation is enabled")
    security = cfg.get("security") or {}
    if not structural:
        if security.get("environment_policy") != "allowlist":
            errors.append("security.environment_policy: only 'allowlist' is supported")
        if not security.get("untrusted_agent_output", True):
            errors.append("security.untrusted_agent_output: cannot be disabled (mandatory policy)")
    allow_extra = security.get("environment_allowlist") or []
    if not isinstance(allow_extra, list) or not all(isinstance(x, str) for x in allow_extra):
        errors.append("security.environment_allowlist: must be a list of variable names")
    limits = cfg.get("limits") or {}
    for key in ("max_output_bytes", "max_artifact_bytes", "max_run_seconds"):
        value = limits.get(key)
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            errors.append("limits.%s: must be a non-negative integer" % key)
    if "cost_budget" in limits and limits.get("cost_budget") is not None:
        warnings.append("limits.cost_budget: cost accounting is estimated only; no provider usage data is available in this implementation")
    return errors, warnings


def agent_max_concurrency(cfg, agent_id):
    value = ((cfg.get("agents") or {}).get("max_concurrency") or {}).get(agent_id)
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None
