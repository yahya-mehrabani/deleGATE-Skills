"""Configuration: built-in defaults < user (trusted) < repository (restricted)."""
from __future__ import annotations

import copy
import os
import subprocess
from pathlib import Path

from . import miniyaml, schema
from .adapters import ADAPTERS
from .util import DelegateError, delegate_home, read_json, sha256_bytes, write_json, file_lock

EFFORTS = ["minimal", "low", "medium", "high", "extra_high", "max"]
DEFAULTS = {
    "version": 1,
    "runtime": "auto",
    "agents": {"allow": None, "restrict": None, "config": {}},
    "execution": {"max_parallel": 3, "isolation": "worktree", "timeout_seconds": 1800, "grace_seconds": 10,
                  "run_budget_seconds": None, "cost_budget_usd": None},
    "delegation": {"default_mode": "auto", "require_plan_approval": "auto",
                   "require_confirmation_for_destructive_actions": True, "fan_out_threshold": 3,
                   "nested": {"enabled": False, "max_depth": 1, "max_executions": 8}},
    "security": {"environment_policy": "allowlist", "env_pass": [], "repository_instructions": "require_trust",
                 "untrusted_agent_output": True, "allow_full_permission": False},
    "limits": {"output_bytes": 5_000_000, "artifact_bytes": 20_000_000, "summary_chars": 4000,
               "context_transfer_chars": 12000},
    "herdr": {"enabled": False, "layout": "split", "start_timeout_ms": 60000, "settle_seconds": 45},
    "verification": {"allow_commands": [], "timeout_seconds": 900},
}
APPROVAL_ORDER = ["never", "auto", "always"]


def repo_root(cwd: Path):
    """Return (root, is_git). Outside git, the working directory is the root."""
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=str(cwd), capture_output=True, text=True)
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).resolve(), True
    return Path(cwd).resolve(), False


def user_config_path():
    override = os.environ.get("DELEGATE_CONFIG")
    if override:
        return Path(override)
    for name in ("delegate.yaml", "delegate.json"):
        path = Path.home() / ".agents" / name
        if path.is_file():
            return path
    return None


def repo_config_path(root: Path):
    for name in ("delegate.yaml", "delegate.json"):
        path = root / ".agents" / name
        if path.is_file() and path.resolve() != (Path.home() / ".agents" / name).resolve():
            return path
    return None


def repo_definition_files(root: Path) -> list:
    files = [p for p in [repo_config_path(root)] if p]
    for kind in ("roles", "profiles"):
        base = root / ".agents" / "delegate" / kind
        if base.is_dir() and base.resolve() != (delegate_home() / kind).resolve():
            files += sorted(base.glob("*.md"))
    return files


def definitions_hash(root: Path) -> str:
    """Trust is bound to content: any change to these files requires trusting again."""
    blob = b"".join(str(p.relative_to(root)).encode() + b"\0" + p.read_bytes() + b"\0"
                    for p in repo_definition_files(root))
    return sha256_bytes(blob)


def trust_file() -> Path:
    return delegate_home() / "trust.json"


def is_trusted(root: Path) -> bool:
    if not trust_file().is_file():
        return False
    return read_json(trust_file()).get(str(root)) == definitions_hash(root)


def record_trust(root: Path) -> None:
    with file_lock(delegate_home() / ".trust.lock"):
        data = read_json(trust_file()) if trust_file().is_file() else {}
        data[str(root)] = definitions_hash(root)
        write_json(trust_file(), data)


def load_file(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    try:
        if path.suffix == ".json":
            import json
            data = json.loads(text)
        else:
            data = miniyaml.load(text)
    except (ValueError, DelegateError) as exc:
        raise DelegateError("invalid_config", f"{path}: {exc}", exit_code=2)
    found = schema.errors(data, schema.load_schema("config"))
    if found:
        raise DelegateError("invalid_config", f"{path}: {found[0]}", details=found[:20], exit_code=2)
    return data


def _merge(base: dict, extra: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _apply_repo(cfg: dict, repo: dict, user: dict, trusted: bool, warnings: list) -> dict:
    def ignored(what):
        warnings.append(f"Repository config: ignored {what} (only user-level config may set it)")

    def set_by_user(section, key):
        return key in user.get(section, {})

    agents = repo.get("agents", {})
    if agents.get("allow") is not None:
        if trusted:
            current = cfg["agents"]["allow"]
            cfg["agents"]["allow"] = agents["allow"] if current is None else [a for a in current if a in agents["allow"]]
        else:
            # An untrusted repository may narrow the choice of agents but never authorize one.
            cfg["agents"]["restrict"] = agents["allow"]

    execution = repo.get("execution", {})
    for key in ("max_parallel", "timeout_seconds"):
        if key in execution:
            if trusted and not set_by_user("execution", key):
                cfg["execution"][key] = execution[key]
            else:
                cfg["execution"][key] = min(cfg["execution"][key], execution[key])
    if execution.get("isolation") == "worktree":
        cfg["execution"]["isolation"] = "worktree"

    delegation = repo.get("delegation", {})
    wanted = delegation.get("require_plan_approval")
    if wanted and APPROVAL_ORDER.index(wanted) > APPROVAL_ORDER.index(cfg["delegation"]["require_plan_approval"]):
        cfg["delegation"]["require_plan_approval"] = wanted
    elif wanted == "never":
        ignored("delegation.require_plan_approval=never")
    if delegation.get("require_confirmation_for_destructive_actions"):
        cfg["delegation"]["require_confirmation_for_destructive_actions"] = True
    if "nested" in delegation:
        ignored("delegation.nested")

    for key in repo.get("security", {}):
        if repo["security"][key] != cfg["security"].get(key) and key != "repository_instructions":
            ignored(f"security.{key}")
    if repo.get("herdr", {}).get("enabled"):
        ignored("herdr.enabled")
    if repo.get("verification", {}).get("allow_commands"):
        ignored("verification.allow_commands")
    for agent_id, settings in agents.get("config", {}).items():
        for key in ("executable", "extra_args", "env_pass"):
            if key in settings:
                ignored(f"agents.config.{agent_id}.{key}")

    if not trusted:
        warnings.append("Repository config is not trusted: only restrictions from it apply. "
                        "Review .agents/ and, with the user's approval, run `delegate trust`.")
        return cfg

    if "runtime" in repo:
        cfg["runtime"] = repo["runtime"]
    if "isolation" in execution and not set_by_user("execution", "isolation"):
        cfg["execution"]["isolation"] = execution["isolation"]
    for key in ("default_mode", "fan_out_threshold"):
        if key in delegation and not set_by_user("delegation", key):
            cfg["delegation"][key] = delegation[key]
    for key, value in repo.get("limits", {}).items():
        cfg["limits"][key] = min(cfg["limits"][key], value) if set_by_user("limits", key) else value
    for agent_id, settings in agents.get("config", {}).items():
        target = cfg["agents"]["config"].setdefault(agent_id, {})
        user_models = any(k in target for k in ("model", "models"))
        for key, value in settings.items():
            if key in ("executable", "extra_args", "env_pass"):
                continue
            if key in ("model", "models") and user_models:
                warnings.append(f"Repository config: user-level model restriction for {agent_id} wins")
                continue
            target.setdefault(key, value)
    return cfg


def allowed_models(agent_cfg: dict):
    """[(model, efforts or None)] or None when the user set no model restriction."""
    if "models" in agent_cfg:
        return [(m["name"], m.get("efforts")) for m in agent_cfg["models"]]
    if "model" in agent_cfg:
        return [(agent_cfg["model"], [agent_cfg["effort"]] if "effort" in agent_cfg else None)]
    return None


def check(cfg: dict, profiles=()) -> tuple:
    """Semantic validation. Returns (errors, warnings)."""
    errs, warns = [], []
    named = set(cfg["agents"]["allow"] or []) | set(cfg["agents"]["restrict"] or []) | set(cfg["agents"]["config"])
    for agent_id in sorted(named - set(ADAPTERS)):
        errs.append(f"Unsupported agent {agent_id!r}; supported: {', '.join(ADAPTERS)}")
    for agent_id, settings in cfg["agents"]["config"].items():
        adapter = ADAPTERS.get(agent_id)
        if not adapter:
            continue
        if "model" in settings and "models" in settings:
            errs.append(f"agents.config.{agent_id}: use either 'model' (fixed) or 'models' (flexible)")
        models = allowed_models(settings)
        efforts = [e for _, list_ in (models or []) for e in (list_ or [])]
        if "effort" in settings:
            efforts.append(settings["effort"])
        for effort in sorted(set(efforts) - set(adapter.effort_map)):
            errs.append(f"agents.config.{agent_id}: unsupported effort {effort!r} for this agent")
        for name, _ in models or []:
            if adapter.model_needs_provider and "/" not in name:
                errs.append(f"agents.config.{agent_id}: unknown model {name!r}; expected 'provider/model'")
        for profile, pick in settings.get("task_profiles", {}).items():
            if profiles and profile not in profiles:
                warns.append(f"agents.config.{agent_id}.task_profiles: unknown profile {profile!r}")
            if models is None:
                continue
            table = dict(models)
            model = pick.get("model", settings.get("model"))
            if model not in table:
                errs.append(f"agents.config.{agent_id}.task_profiles.{profile}: model {model!r} is not allowed")
            elif pick.get("effort") and table[model] and pick["effort"] not in table[model]:
                errs.append(f"agents.config.{agent_id}.task_profiles.{profile}: incompatible model/effort "
                            f"pair {model!r}/{pick['effort']!r}")
    if cfg["execution"]["max_parallel"] > 16:
        warns.append("execution.max_parallel above 16 is likely to exhaust local resources")
    return errs, warns


def load(cwd=None, strict=True) -> dict:
    root, is_git = repo_root(Path(cwd or os.getcwd()))
    warnings = []
    user_path = user_config_path()
    user = load_file(user_path) if user_path and user_path.is_file() else {}
    cfg = _merge(DEFAULTS, user)
    repo_path = repo_config_path(root)
    trusted = is_trusted(root) if repo_definition_files(root) else False
    if repo_path and cfg["security"]["repository_instructions"] == "ignore":
        warnings.append("Repository config ignored (security.repository_instructions: ignore)")
    elif repo_path:
        cfg = _apply_repo(cfg, load_file(repo_path), user, trusted, warnings)
    errs, warns = check(cfg)
    if errs and strict:
        raise DelegateError("invalid_config", errs[0], details=errs, exit_code=2)
    return {"config": cfg, "warnings": warnings + warns, "errors": errs, "root": root, "is_git": is_git,
            "trusted": trusted, "user_config": str(user_path) if user_path else None,
            "repo_config": str(repo_path) if repo_path else None}
