"""Credential redaction and environment allowlisting.

Agent output, logs and state must never carry secrets. Two mechanisms:

1. ``redact_text`` — pattern-based redaction applied to anything persisted
   (stdout/stderr copies, results, summaries) when security.redaction is on.
2. ``build_child_env`` — allowlist-based environment inheritance. Agent
   processes receive ONLY the variables on the allowlist (plus per-agent
   additions configured in ``security.environment_allowlist``). Credentials
   sitting in the parent environment are excluded unless explicitly
   allowlisted — installation or availability never implies authorization.
"""

import os
import re

SECRET_PATTERNS = [
    ("openai-key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("anthropic-key", re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}")),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("aws-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("slack-token", re.compile(r"xox[bpaoe]-[A-Za-z0-9-]{10,}")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{8,}")),
    ("bearer", re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=:-]{16,}")),
    (
        "kv-secret",
        re.compile(
            r"(?i)\b(api[_-]?key|secret|token|password|passwd|credential)\b\s*[=:]\s*[\"']?[A-Za-z0-9._~+/=+-]{12,}[\"']?"
        ),
    ),
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]

DEFAULT_ENV_ALLOWLIST = [
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE",
    "TERM", "TMPDIR", "TZ", "PYTHONIOENCODING", "PYTHONUNBUFFERED",
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
    "SSH_AUTH_SOCK", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "HERDR_ENV",
]


def redact_text(text):
    if not isinstance(text, str):
        return text
    out = text
    for name, pattern in SECRET_PATTERNS:
        out = pattern.sub(f"[REDACTED:{name}]", out)
    return out


def build_child_env(policy, extra_allow=None, agent_id=None, extra=None):
    """Build the environment dict for a child agent process.

    policy: security section of the effective config.
    extra_allow: additional variable names allowed by config.
    extra: explicit overrides applied last (never sourced from parent env).
    """
    if policy.get("environment_policy") != "allowlist":
        # 'inherit' is only reachable through a user-level override; even then
        # we still drop the obvious credential-bearing variables.
        env = {k: v for k, v in os.environ.items() if not _looks_credentialish(k)}
    else:
        allow = set(DEFAULT_ENV_ALLOWLIST)
        allow.update(policy.get("environment_allowlist") or [])
        if extra_allow:
            allow.update(extra_allow)
        env = {k: v for k, v in os.environ.items() if k in allow}
    if extra:
        env.update(extra)
    return env


def _looks_credentialish(name):
    lowered = name.lower()
    return any(marker in lowered for marker in ("token", "secret", "key", "password", "credential", "auth"))
