"""Registry of agent adapters. Add a CLI by adding a module and listing it here."""
from .agy import AgyAdapter
from .claude import ClaudeAdapter
from .codex import CodexAdapter
from .opencode import OpenCodeAdapter

ADAPTERS = {a.id: a for a in (ClaudeAdapter, CodexAdapter, OpenCodeAdapter, AgyAdapter)}


def get(agent_id: str, settings: dict = None):
    from ..util import DelegateError
    if agent_id not in ADAPTERS:
        raise DelegateError("unsupported_agent", f"Unsupported agent {agent_id!r}", exit_code=2)
    return ADAPTERS[agent_id](settings or {})
