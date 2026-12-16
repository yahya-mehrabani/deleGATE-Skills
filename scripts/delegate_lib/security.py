"""Environment construction: agents get an allowlist, not our whole environment."""
from __future__ import annotations

import os

BASE_ENV = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "TMPDIR", "TZ",
            "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR",
            "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE",
            "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
            "CODEX_HOME", "CLAUDE_CONFIG_DIR")


def build_env(config: dict, agent_settings: dict = None, extra: dict = None) -> dict:
    security = config["security"]
    if security["environment_policy"] == "inherit":
        env = dict(os.environ)
    else:
        wanted = set(BASE_ENV) | set(security.get("env_pass", [])) | set((agent_settings or {}).get("env_pass", []))
        env = {k: v for k, v in os.environ.items() if k in wanted or k.startswith("LC_")}
        for key in list(env):
            explicitly = key in security.get("env_pass", []) or key in (agent_settings or {}).get("env_pass", [])
            if key.lower().endswith("_proxy") and "@" in env[key] and not explicitly:
                del env[key]  # proxy URL carrying credentials
    env.update(extra or {})
    return env
