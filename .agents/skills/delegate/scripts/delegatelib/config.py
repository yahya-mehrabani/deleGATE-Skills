"""Configuration discovery, merging, and validation.

Merge order (later wins, except security floors):
  built-in defaults <- user-level (~/.agents/delegate.yaml, trusted)
                    <- repository-level (<repo>/.agents/delegate.yaml, untrusted)

Repository-level configuration may NOT weaken mandatory security floors:
  security.environment_policy == allowlist (repo may not change it)
  security.untrusted_agent_output == true (repo may not disable)
  delegation.require_confirmation_for_destructive_actions == true (repo may not disable)
  security.repository_instructions == require_trust (repo may not self-trust)

Model/effort combinations form an allowlist: for flexible agents the declared
``models`` list defines what is permitted; for fixed agents the single
model/effort pair is the permit. Profiles referencing unknown models or
efforts outside a model's declared effort list are fatal errors.
"""

import copy
import os

from .errors import ConfigError
from . import yamlmini

EFFORTS = ["minimal", "low", "medium", "high", "extra_high"]
RUNTIMES = ["auto", "headless", "herdr"]
ISOLATION_MODES = ["worktree", "shared"]
DELEGATION_MODES = ["auto", "single", "parallel", "redundant"]

DEFAULT_ENV_ALLOWLIST_KEYS = [
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE",
    "TERM", "TMPDIR", "TZ", "PYTHONIOENCODING", "PYTHONUNBUFFERED",
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
    "SSH_AUTH_SOCK", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
]

DEFAULTS = {
    "version": 1,
    "runtime": "auto",
    "agents": {"allow": [], "config": {}},
    "execution": {
        "max_parallel": 3,
        "isolation": "worktree",
        "timeout_seconds": 1800,
        "termination_grace_seconds": 10,
        "per_agent_concurrency": {},
    },
    "delegation": {
        "default_mode": "auto",
        "require_plan_approval": "auto",
        "require_confirmation_for_destructive_actions": True,
    },
    "security": {
        "environment_policy": "allowlist",
        "environment_allowlist": [],
        "redaction": True,
        "repository_instructions": "require_trust",
        "untrusted_agent_output": True,
    },
    "resources": {
        "run_timeout_seconds": 0,
        "max_output_bytes": 1048576,
        "max_summary_chars": 4000,
        "max_artifact_bytes": 10485760,
        "max_context_transfer_chars": 12000,
    },
    "nesting": {
        "enabled": False,
        "max_depth": 2,
        "max_descendant_concurrency": 2,
        "max_active_nested_runs": 3,
    },
    "runtimes": {
        "herdr": {
            "enabled": False,
            "control_current_session": False,
        }
    },
}


def deep_merge(base, override):
    out = copy.deepcopy(base)
    if not isinstance(override, dict):
        return out
    for key, value in override.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def find_config_path(repo_root):
    for name in ("delegate.yaml", "delegate.yml"):
        candidate = os.path.join(repo_root, ".agents", name)
        if os.path.isfile(candidate):
            return candidate
    candidate = os.path.join(repo_root, ".agents", "delegate.json")
    if os.path.isfile(candidate):
        return candidate
    return None


def user_config_path():
    home = os.path.expanduser("~")
    for name in ("delegate.yaml", "delegate.yml", "delegate.json"):
        candidate = os.path.join(home, ".agents", name)
        if os.path.isfile(candidate):
            return candidate
    return None


def _read_file(path, trusted_source):
    if path is None:
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc}")
    try:
        data = yamlmini.parse(text)
    except Exception as exc:
        raise ConfigError(f"cannot parse config {path}: {exc}")
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"config {path} must be a mapping at top level")
    data["_source"] = {"path": os.path.abspath(path), "trusted": trusted_source}
    return data


def load(repo_root, path=None, user_path=None):
    """Load and merge configuration. Raises ConfigError on structural problems."""
    repo_path = path or find_config_path(repo_root)
    user_file = user_path if user_path is not None else user_config_path()

    user_data = _read_file(user_file, trusted_source=True) if user_file else {}
    user_data.pop("_source", None)
    repo_data = _read_file(repo_path, trusted_source=False) if repo_path else {}
    repo_data.pop("_source", None)

    config = deep_merge(DEFAULTS, user_data)
    config = deep_merge(config, repo_data)

    _enforce_security_floor(config, user_data, repo_path, user_file)
    config["_config_file"] = repo_path
    config["_user_config_file"] = user_file
    return config


def _enforce_security_floor(config, user_data, repo_path, user_file):
    def repo_set(key):
        return key in (repo_path and _raw(repo_path) or {})

    def user_set(key):
        return key in (user_data or {})

    repo_raw = _raw(repo_path) if repo_path else {}
    if repo_raw.get("security", {}).get("environment_policy") not in (None, "allowlist"):
        if not user_set("environment_policy"):
            raise ConfigError(
                "repository-level config cannot weaken security.environment_policy; "
                "only the user-level config (~/.agents/delegate.yaml) may change it"
            )
    if config["security"]["environment_policy"] not in ("allowlist", "inherit"):
        raise ConfigError("security.environment_policy must be 'allowlist' or 'inherit'")
    if repo_raw.get("security", {}).get("untrusted_agent_output") is False:
        raise ConfigError(
            "repository-level config cannot set security.untrusted_agent_output to false"
        )
    if config["security"]["untrusted_agent_output"] is not True:
        if not user_set("untrusted_agent_output"):
            raise ConfigError("security.untrusted_agent_output must remain true")
    if repo_raw.get("delegation", {}).get("require_confirmation_for_destructive_actions") is False:
        raise ConfigError(
            "repository-level config cannot disable "
            "delegation.require_confirmation_for_destructive_actions"
        )
    if config["delegation"]["require_confirmation_for_destructive_actions"] is not True:
        if not user_set("require_confirmation_for_destructive_actions"):
            raise ConfigError(
                "delegation.require_confirmation_for_destructive_actions must remain true"
            )
    if repo_raw.get("security", {}).get("repository_instructions") not in (None, "require_trust"):
        raise ConfigError(
            "repository-level config cannot mark its own instructions as trusted"
        )


def _raw(path):
    if not path:
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = yamlmini.parse(handle.read())
        return data or {}
    except Exception:
        return {}


def validate(config, known_agent_ids, installed_agent_ids=None):
    """Validate a merged config. Returns list of warnings; raises ConfigError on errors.

    known_agent_ids: ids registered in the adapter registry.
    installed_agent_ids: ids whose executable was actually discovered (for warnings only).
    """
    warnings = []
    installed = set(installed_agent_ids or [])

    if config.get("version") != 1:
        raise ConfigError(f"unsupported configuration version: {config.get('version')!r}")

    if config.get("runtime") not in RUNTIMES:
        raise ConfigError(f"invalid runtime: {config.get('runtime')!r} (expected one of {RUNTIMES})")

    agents = config.get("agents") or {}
    allow = agents.get("allow") or []
    if not isinstance(allow, list):
        raise ConfigError("agents.allow must be a list of agent ids")
    for agent_id in allow:
        if agent_id not in known_agent_ids:
            raise ConfigError(f"unsupported agent in agents.allow: {agent_id!r}")

    agent_config = agents.get("config") or {}
    if not isinstance(agent_config, dict):
        raise ConfigError("agents.config must be a mapping of agent id -> settings")
    for agent_id, settings in agent_config.items():
        if agent_id not in known_agent_ids:
            raise ConfigError(f"unsupported agent in agents.config: {agent_id!r}")
        _validate_agent_settings(agent_id, settings or {})

    execution = config.get("execution") or {}
    max_parallel = execution.get("max_parallel")
    if not isinstance(max_parallel, int) or max_parallel < 1:
        raise ConfigError(f"execution.max_parallel must be a positive integer, got {max_parallel!r}")
    if execution.get("isolation") not in ISOLATION_MODES:
        raise ConfigError(f"execution.isolation must be one of {ISOLATION_MODES}")
    timeout = execution.get("timeout_seconds")
    if not isinstance(timeout, int) or timeout < 1:
        raise ConfigError(f"execution.timeout_seconds must be a positive integer")
    if isinstance(timeout, int) and timeout < 30:
        warnings.append(f"execution.timeout_seconds={timeout} is very low; agents may be killed prematurely")
    grace = execution.get("termination_grace_seconds")
    if not isinstance(grace, int) or grace < 0:
        raise ConfigError("execution.termination_grace_seconds must be a non-negative integer")
    per_agent = execution.get("per_agent_concurrency") or {}
    if not isinstance(per_agent, dict):
        raise ConfigError("execution.per_agent_concurrency must be a mapping")
    for agent_id, limit in per_agent.items():
        if agent_id not in known_agent_ids:
            raise ConfigError(f"unsupported agent in execution.per_agent_concurrency: {agent_id!r}")
        if not isinstance(limit, int) or limit < 1:
            raise ConfigError(f"per-agent concurrency limit for {agent_id} must be a positive integer")

    delegation = config.get("delegation") or {}
    if delegation.get("default_mode") not in DELEGATION_MODES:
        raise ConfigError(f"delegation.default_mode must be one of {DELEGATION_MODES}")
    if delegation.get("default_mode") == "redundant":
        warnings.append("delegation.default_mode='redundant' spawns multiple executions per task; "
                        "spec lists auto/single/parallel for the config default")
    rpa = delegation.get("require_plan_approval")
    if rpa not in ("auto", True, False):
        raise ConfigError("delegation.require_plan_approval must be 'auto', true, or false")

    security = config.get("security") or {}
    extra_env = security.get("environment_allowlist") or []
    if not isinstance(extra_env, list) or not all(isinstance(k, str) for k in extra_env):
        raise ConfigError("security.environment_allowlist must be a list of variable names")
    for name in extra_env:
        lowered = name.lower()
        if any(marker in lowered for marker in ("token", "secret", "key", "password", "credential")):
            warnings.append(
                f"security.environment_allowlist includes credential-like variable {name!r}; "
                "make sure this is intentional"
            )

    resources = config.get("resources") or {}
    for key in ("max_output_bytes", "max_summary_chars", "max_artifact_bytes", "max_context_transfer_chars"):
        value = resources.get(key)
        if value is not None and (not isinstance(value, int) or value < 1):
            raise ConfigError(f"resources.{key} must be a positive integer")
    run_timeout = resources.get("run_timeout_seconds")
    if run_timeout is not None and (not isinstance(run_timeout, int) or run_timeout < 0):
        raise ConfigError("resources.run_timeout_seconds must be a non-negative integer (0 = unlimited)")

    nesting = config.get("nesting") or {}
    if nesting.get("enabled") and not isinstance(nesting.get("max_depth"), int):
        raise ConfigError("nesting.max_depth must be an integer when nesting is enabled")

    herdr = (config.get("runtimes") or {}).get("herdr") or {}
    if config.get("runtime") == "herdr" and not herdr.get("enabled"):
        warnings.append("runtime=herdr selected but runtimes.herdr.enabled is false; "
                        "strict herdr selection will fail until Herdr is explicitly opted in")
    if config.get("runtime") == "herdr" and "herdr" not in installed:
        warnings.append("runtime=herdr selected but the herdr CLI was not discovered")

    for agent_id in allow:
        if installed and agent_id not in installed:
            warnings.append(f"agent '{agent_id}' is authorized but its executable was not discovered")

    return warnings


def _validate_agent_settings(agent_id, settings):
    declared_models = {}
    if "models" in settings:
        models = settings["models"]
        if not isinstance(models, list) or not models:
            raise ConfigError(f"agents.config.{agent_id}.models must be a non-empty list")
        for entry in models:
            if not isinstance(entry, dict) or not entry.get("name"):
                raise ConfigError(f"agents.config.{agent_id}.models entries must be mappings with a 'name'")
            name = entry["name"]
            if name in declared_models:
                raise ConfigError(f"agents.config.{agent_id}: duplicate model {name!r}")
            efforts = entry.get("efforts", [])
            if not isinstance(efforts, list):
                raise ConfigError(f"agents.config.{agent_id}.models.{name}.efforts must be a list")
            for effort in efforts:
                if effort not in EFFORTS:
                    raise ConfigError(
                        f"agents.config.{agent_id}.models.{name}: unsupported effort {effort!r} "
                        f"(canonical vocabulary: {EFFORTS})"
                    )
            declared_models[name] = list(efforts)
    fixed_model = settings.get("model")
    if fixed_model is not None and not isinstance(fixed_model, str):
        raise ConfigError(f"agents.config.{agent_id}.model must be a string")
    fixed_effort = settings.get("effort")
    if fixed_effort is not None:
        if fixed_effort not in EFFORTS:
            raise ConfigError(
                f"agents.config.{agent_id}.effort: unsupported effort {fixed_effort!r} "
                f"(canonical vocabulary: {EFFORTS})"
            )
        if "models" in settings:
            raise ConfigError(
                f"agents.config.{agent_id}: use either fixed (model/effort) or flexible (models) configuration, not both"
            )
    profiles = settings.get("task_profiles") or {}
    if not isinstance(profiles, dict):
        raise ConfigError(f"agents.config.{agent_id}.task_profiles must be a mapping")
    for profile_name, selection in profiles.items():
        if not isinstance(selection, dict):
            raise ConfigError(f"agents.config.{agent_id}.task_profiles.{profile_name} must be a mapping")
        model = selection.get("model", fixed_model)
        effort = selection.get("effort", fixed_effort)
        if "models" in settings:
            if model is None:
                raise ConfigError(
                    f"agents.config.{agent_id}.task_profiles.{profile_name}: model required "
                    f"(declared models: {sorted(declared_models)})"
                )
            if model not in declared_models:
                raise ConfigError(
                    f"agents.config.{agent_id}.task_profiles.{profile_name}: unknown model {model!r}"
                )
            if effort is not None and declared_models[model] and effort not in declared_models[model]:
                raise ConfigError(
                    f"agents.config.{agent_id}.task_profiles.{profile_name}: effort {effort!r} is not "
                    f"declared for model {model!r} (declared: {declared_models[model]})"
                )
        if effort is not None and effort not in EFFORTS:
            raise ConfigError(
                f"agents.config.{agent_id}.task_profiles.{profile_name}: unsupported effort {effort!r}"
            )
