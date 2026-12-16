"""Adapter registration and authorized discovery."""
from __future__ import annotations
from typing import Any
from .cli import ClaudeAdapter, CodexAdapter, OpenCodeAdapter, GeminiAdapter, AntigravityAdapter
from ..errors import AuthorizationError

ADAPTER_TYPES = {
    "claude": ClaudeAdapter,
    "codex": CodexAdapter,
    "opencode": OpenCodeAdapter,
    "gemini": GeminiAdapter,
    "antigravity": AntigravityAdapter,
}


def discover_agents(config: dict[str, Any], requested: list[str] | None = None, trust_repository: bool = False, run_approvals: set[str] | None = None) -> list[dict[str, Any]]:
    # Discovery and authorization are deliberately separate. With no allowlist,
    # enumerate every installed adapter but authorize none merely because it exists.
    trusted_allow = config.get("_trusted_agent_allow")
    repo_allow = config.get("_repo_agent_allow")
    if trusted_allow is not None:
        authorized = set(trusted_allow)
        if trust_repository and repo_allow is not None:
            authorized &= set(repo_allow)
    elif repo_allow is not None and trust_repository:
        authorized = set(repo_allow)
    else:
        authorized = set()
    if trusted_allow is None and (repo_allow is None or trust_repository) and run_approvals:
        authorized |= set(run_approvals)
    if requested:
        unknown = set(requested) - set(ADAPTER_TYPES)
        if unknown:
            raise AuthorizationError(f"Unknown requested agent IDs: {', '.join(sorted(unknown))}")
        candidate_ids = set(requested)
    else:
        candidate_ids = set(ADAPTER_TYPES)
    discovered: list[dict[str, Any]] = []
    for agent_id, adapter_type in ADAPTER_TYPES.items():
        if agent_id not in candidate_ids:
            continue
        agent_cfg = config.get("agents", {}).get("config", {}).get(agent_id, {})
        trusted_cfg = config.get("_trusted_agent_config", {}).get(agent_id, {})
        # Agent authorization is distinct from configuration. Permission-mode
        # settings are trusted-user-only; repository configuration cannot grant them.
        adapter = adapter_type({"allow": sorted(authorized), **agent_cfg,
                                "_trusted_permission_mode": trusted_cfg.get("permission_mode")})
        capability = adapter.discover().to_dict()
        capability["authorized"] = agent_id in authorized
        capability["eligible"] = bool(capability["installed"] and capability["supported"] and capability["authorized"])
        capability["authorization_source"] = (
            "user_allowlist" if trusted_allow is not None and agent_id in set(trusted_allow) else
            "trusted_repository_allowlist" if trust_repository and repo_allow is not None and agent_id in set(repo_allow) else
            "run_approval" if run_approvals and agent_id in run_approvals else "none"
        )
        discovered.append(capability)
    return discovered


def create_adapter(agent_id: str, config: dict[str, Any]):
    try:
        adapter_type = ADAPTER_TYPES[agent_id]
    except KeyError as exc:
        raise AuthorizationError(f"No adapter registered for agent {agent_id!r}") from exc
    agent_cfg = config.get("agents", {}).get("config", {}).get(agent_id, {})
    trusted_cfg = config.get("_trusted_agent_config", {}).get(agent_id, {})
    return adapter_type({**agent_cfg, "_trusted_permission_mode": trusted_cfg.get("permission_mode")})
