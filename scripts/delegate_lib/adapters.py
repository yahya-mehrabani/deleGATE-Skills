"""Agent Adapter registry, capability/version/auth discovery, command building, output parsing, and error classification."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .common import EFFORTS, Refused, SCHEMA_VERSION, SKILL_DIR, log_diag, read_json
from .config import agent_settings
from .schemas import load_schema, validate_schema
from .security import redact_secrets


def adapter_dirs() -> list[Path]:
    """Trusted adapter directories only (skill built-in, user config, DELEGATE_ADAPTER_DIRS). Never repository-local."""
    dirs = [SKILL_DIR / "agents" / "adapters", Path.home() / ".config" / "delegate" / "adapters"]
    extra = os.environ.get("DELEGATE_ADAPTER_DIRS", "")
    for item in extra.split(os.pathsep):
        if item:
            dirs.append(Path(item))
    return dirs


def load_adapters() -> dict[str, dict[str, Any]]:
    adapters: dict[str, dict[str, Any]] = {}
    cap_schema = load_schema("capability")
    for directory in adapter_dirs():
        if not directory.is_dir():
            continue
        for fpath in sorted(directory.glob("*.json")):
            try:
                data = read_json(fpath)
                data.setdefault("schema_version", SCHEMA_VERSION)
                data.setdefault("supported_runtimes", ["headless"])
                errs = validate_schema(data, cap_schema)
                if errs:
                    log_diag(f"warning: skipping invalid adapter {fpath}: {'; '.join(errs)}")
                    continue
                adapters[data["id"]] = data
            except Exception as exc:
                log_diag(f"warning: failed loading adapter {fpath}: {exc}")
    return adapters


def _parse_semver(raw: str | None, regex: str | None = None) -> tuple[int, ...] | None:
    if not raw:
        return None
    pattern = regex or r"(\d+\.\d+\.\d+)"
    m = re.search(pattern, raw)
    if not m:
        m = re.search(r"(\d+\.\d+)", raw)
    if not m:
        return None
    try:
        return tuple(int(x) for x in m.group(1).split("."))
    except ValueError:
        return None


def probe_cli_version(adapter: dict[str, Any]) -> tuple[str | None, str | None]:
    exe = shutil.which(adapter["executable"])
    if not exe:
        return None, None
    try:
        proc = subprocess.run(
            [exe, *(adapter.get("version_args") or ["--version"])],
            capture_output=True,
            text=True,
            timeout=10,
        )
        out_text = (proc.stdout or proc.stderr or "").strip()
        first_line = out_text.splitlines()[0].strip() if out_text else None
        return exe, first_line
    except Exception:
        return exe, None


def evaluate_capabilities(adapter: dict[str, Any], cli_version: str | None) -> tuple[dict[str, Any], list[str]]:
    """Return version-aware capabilities and effective limitations."""
    caps = dict(adapter.get("capabilities") or {})
    limitations = list(adapter.get("limitations") or [])
    constraints = adapter.get("version_constraints") or []
    if constraints:
        parsed = _parse_semver(cli_version, adapter.get("version_regex"))
        for rule in constraints:
            min_v = _parse_semver(rule.get("min_version"))
            req_caps = rule.get("requires_capabilities") or []
            if parsed is None:
                for c in req_caps:
                    if caps.get(c) is True:
                        caps[c] = "unknown"
                limitations.append(
                    f"CLI version could not be parsed ({cli_version!r}); capabilities {req_caps} marked 'unknown'."
                )
            elif min_v is not None and parsed < min_v:
                for c in req_caps:
                    caps[c] = False
                limitations.append(
                    f"Installed CLI version {cli_version!r} is below minimum {rule['min_version']}; disabled {req_caps}."
                )
    return caps, limitations


def check_auth(adapter: dict[str, Any], exe_path: str | None) -> dict[str, Any]:
    """Perform a safe non-interactive auth check when supported by the adapter."""
    if not exe_path:
        return {"status": "unknown", "reason": "executable not installed"}
    cfg = adapter.get("auth_check") or {}
    args = cfg.get("args") or []
    parser = cfg.get("parser") or "none"
    if not args or parser == "none":
        return {"status": "unknown", "reason": "no non-interactive auth probe supported"}
    try:
        proc = subprocess.run([exe_path, *args], capture_output=True, text=True, timeout=10)
    except Exception as exc:
        return {"status": "unknown", "reason": f"auth check failed to run: {exc}"}

    raw = (proc.stdout or "") + "\n" + (proc.stderr or "")
    red_raw, _ = redact_secrets(raw)

    if parser == "claude_json":
        try:
            obj = json.loads(proc.stdout or "{}")
            logged = obj.get("loggedIn")
            if logged is True:
                return {"status": "authenticated", "method": obj.get("authMethod") or "claude"}
            if logged is False:
                return {"status": "unauthenticated", "reason": "loggedIn=false"}
        except Exception:
            pass
        return {"status": "unknown", "reason": "unparseable claude auth JSON"}

    if parser == "codex_text":
        low = red_raw.lower()
        if proc.returncode == 0 and ("logged in" in low or "authenticated" in low):
            return {"status": "authenticated", "method": "codex"}
        if "not logged in" in low or "unauthenticated" in low or proc.returncode != 0:
            return {"status": "unauthenticated", "reason": red_raw.strip()[:200] or f"exit {proc.returncode}"}
        return {"status": "unknown", "reason": red_raw.strip()[:200]}

    if parser == "opencode_list":
        low = red_raw.lower()
        if "no authenticated" in low or proc.returncode != 0:
            return {"status": "unauthenticated", "reason": "no authenticated integrations"}
        if red_raw.strip():
            return {"status": "authenticated", "method": "opencode"}
        return {"status": "unknown", "reason": "empty auth list"}

    if parser == "devin_status":
        low = red_raw.lower()
        if proc.returncode == 0 and ("logged in" in low or "authenticated" in low) and "not logged in" not in low:
            return {"status": "authenticated", "method": "devin"}
        if "not logged in" in low or proc.returncode != 0:
            return {"status": "unauthenticated", "reason": red_raw.strip()[:200] or f"exit {proc.returncode}"}
        return {"status": "unknown", "reason": red_raw.strip()[:200]}

    return {"status": "unknown", "reason": f"unsupported auth parser {parser!r}"}


def discover_agents(
    cfg: dict[str, Any],
    *,
    only: set[str] | None = None,
    runtime_filter: str | None = None,
    probe_auth: bool = True,
) -> list[dict[str, Any]]:
    adapters = load_adapters()
    allow = (cfg.get("agents") or {}).get("allow")
    target_runtime = runtime_filter or cfg.get("runtime", "auto")
    results: list[dict[str, Any]] = []

    for aid, ad in sorted(adapters.items()):
        exe, ver = probe_cli_version(ad)
        caps, limitations = evaluate_capabilities(ad, ver)
        auth = check_auth(ad, exe) if probe_auth else {"status": "unknown", "reason": "auth probe skipped"}
        reasons: list[str] = []
        if not exe:
            reasons.append("not installed")
        authorized = (
            (allow is not None and aid in allow)
            or (allow is None and only is not None and aid in only)
        )
        authorization_mode = (
            "allowlist"
            if allow is not None
            else ("request_only" if only is not None else "default_discovery_unconfirmed")
        )
        if allow is not None and aid not in allow:
            reasons.append("not in agents.allow")
        if only is not None and aid not in only:
            reasons.append("not selected in --only filter")
        if allow is None and only is None:
            reasons.append("not explicitly authorized yet (no agents.allow; confirm with user or pass --only)")
        if auth["status"] == "unauthenticated":
            reasons.append(f"not authenticated ({auth.get('reason', 'unauthenticated')})")

        sup_runtimes = list(ad.get("supported_runtimes") or [])
        if target_runtime == "headless" and caps.get("headless") is not True:
            reasons.append("headless runtime not supported")
        elif target_runtime == "herdr" and ("herdr" not in sup_runtimes or caps.get("herdr") is False):
            reasons.append("herdr runtime not supported")
        elif target_runtime == "auto":
            if caps.get("headless") is not True and "herdr" not in sup_runtimes:
                reasons.append("no compatible runtime supported")

        results.append(
            {
                "id": aid,
                "display_name": ad.get("display_name"),
                "executable": ad.get("executable"),
                "executable_path": exe,
                "cli_version": ver,
                "installed": bool(exe),
                "authorized": authorized,
                "authorization_mode": authorization_mode,
                "authentication": auth,
                "adapter_version": ad.get("adapter_version"),
                "adapter_verified": bool(ad.get("verified", False)),
                "verified_against_version": ad.get("verified_against_version"),
                "supported_runtimes": sup_runtimes,
                "herdr_kind": ad.get("herdr_kind"),
                "capabilities": caps,
                "effort_mapping": ad.get("effort_mapping") or {},
                "limitations": limitations,
                "eligible": not reasons,
                "ineligible_reasons": reasons,
            }
        )
    return results


def resolve_model_and_effort(
    cfg: dict[str, Any],
    adapter: dict[str, Any],
    profile: str,
    requested_model: str | None,
    requested_effort: str | None,
    *,
    caps: dict[str, Any] | None = None,
) -> tuple[str | None, str | None, str]:
    """Enforce precedence (1 explicit, 2 task_profile, 3 flexible/fixed config, 4 agent default) and capability validation."""
    aid = adapter["id"]
    pairs, names, fixed, pdef = agent_settings(cfg, aid, profile)
    eff_caps = caps or adapter.get("capabilities") or {}

    if requested_model is None and requested_effort is None:
        if pdef:
            model, effort = pdef[0], pdef[1]
            reason = "task profile configuration"
        elif fixed:
            model, effort = fixed[0], fixed[1]
            reason = "fixed agent configuration"
        elif pairs:
            raise Refused(
                f"{aid} uses a flexible model allowlist; specify --model and --effort from {sorted(pairs)}"
            )
        else:
            model, effort = None, None
            reason = "agent default (no model configured)"
    else:
        model = requested_model
        effort = requested_effort
        reason = "explicit task selection"
        if model is None and fixed:
            model = fixed[0]
        elif model is None and pdef:
            model = pdef[0]
        if effort is None and fixed and (model is None or model == fixed[0]):
            effort = fixed[1]
        elif effort is None and pdef and (model is None or model == pdef[0]):
            effort = pdef[1]

    if model is not None and names is not None and model not in names:
        raise Refused(f"model {model!r} is not in configured allowlist for {aid}: {sorted(names)}")
    if model is not None and eff_caps.get("model_selection") is False:
        raise Refused(f"adapter {aid} does not support model selection")

    if pairs is not None and (model, effort) not in pairs:
        if (model, None) not in pairs:
            raise Refused(f"model/effort pair ({model!r}, {effort!r}) not allowed for {aid}: {sorted(pairs)}")

    if effort is not None:
        if effort not in EFFORTS:
            raise Refused(f"unknown canonical effort {effort!r}; expected one of {list(EFFORTS)}")
        mapping = adapter.get("effort_mapping") or {}
        if eff_caps.get("effort_selection") is False or effort not in mapping or not (adapter.get("headless") or {}).get("effort_args"):
            raise Refused(
                f"adapter {aid} cannot map canonical effort {effort!r}; refusing to silently substitute another level"
            )

    return model, effort, reason


def build_headless_argv(
    adapter: dict[str, Any],
    model: str | None,
    effort: str | None,
    access: str,
    prompt_text: str,
    prompt_file: str | Path,
) -> list[str]:
    h = adapter.get("headless") or {}
    base_argv = [x.replace("{prompt_file}", str(prompt_file)) for x in (h.get("argv") or [])]
    if not base_argv:
        raise Refused(f"adapter {adapter['id']} defines no headless argv")

    argv = list(base_argv)
    if model and h.get("model_args"):
        argv.extend(x.replace("{model}", model) for x in h["model_args"])
    if effort:
        mapped = str((adapter.get("effort_mapping") or {})[effort])
        argv.extend(x.replace("{effort}", mapped) for x in (h.get("effort_args") or []))

    perm_key = "read_only" if access == "read_only" else "write"
    perm_args = (h.get("permission_args") or {}).get(perm_key) or []
    argv.extend(perm_args)

    via = h.get("prompt_via", "stdin")
    if via == "arg":
        if any("{prompt}" in item for item in argv):
            argv = [item.replace("{prompt}", prompt_text) for item in argv]
        else:
            argv.append(prompt_text)
    elif via == "file_arg":
        if "{prompt_file}" not in " ".join(h.get("argv") or []):
            raise Refused(f"adapter {adapter['id']} uses prompt_via=file_arg without {{prompt_file}} placeholder")
    return argv


def parse_agent_output(adapter: dict[str, Any], raw_text: str) -> dict[str, Any]:
    """Extract summary, observable effective model/effort, and usage ONLY if emitted by CLI."""
    parser = (adapter.get("headless") or {}).get("output_parser", "text")
    parsed: dict[str, Any] = {
        "summary": None,
        "effective_model": None,
        "effective_effort": None,
        "usage": None,
        "session_id": None,
    }
    stripped = raw_text.strip()
    if not stripped:
        return parsed

    if parser in ("claude_json", "agy_json", "opencode_json"):
        # CLI may print single JSON object or last JSON line after diagnostics.
        candidate_lines = [stripped] + [ln.strip() for ln in reversed(stripped.splitlines()) if ln.strip().startswith("{")]
        for cand in candidate_lines:
            try:
                obj = json.loads(cand)
            except Exception:
                continue
            if isinstance(obj, dict):
                parsed["session_id"] = obj.get("session_id") or obj.get("conversation_id")
                for key in ("result", "response", "text", "message", "output"):
                    if isinstance(obj.get(key), str) and obj[key].strip():
                        parsed["summary"] = obj[key].strip()
                        break
                if isinstance(obj.get("model"), str):
                    parsed["effective_model"] = obj["model"]
                elif isinstance(obj.get("modelUsage"), dict) and len(obj["modelUsage"]) == 1:
                    parsed["effective_model"] = next(iter(obj["modelUsage"]))
                if isinstance(obj.get("effort"), str):
                    parsed["effective_effort"] = obj["effort"]
                usage = obj.get("usage")
                cost = obj.get("total_cost_usd")
                if isinstance(usage, dict) or isinstance(cost, (int, float)):
                    parsed["usage"] = {
                        "reported": True,
                        "input_tokens": (usage or {}).get("input_tokens"),
                        "output_tokens": (usage or {}).get("output_tokens"),
                        "total_cost_usd": cost,
                    }
                return parsed

    if parser == "codex_jsonl":
        messages: list[str] = []
        usage_total: dict[str, Any] = {}
        for line in stripped.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if not isinstance(ev, dict):
                continue
            if ev.get("thread_id") and not parsed["session_id"]:
                parsed["session_id"] = ev["thread_id"]
            if isinstance(ev.get("model"), str):
                parsed["effective_model"] = ev["model"]
            if ev.get("type") in ("item.completed", "message", "agent_message"):
                item = ev.get("item") if isinstance(ev.get("item"), dict) else ev
                if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                    messages.append(item["text"])
                elif isinstance(item.get("content"), str):
                    messages.append(item["content"])
            if isinstance(ev.get("usage"), dict):
                usage_total = {
                    "reported": True,
                    "input_tokens": ev["usage"].get("input_tokens"),
                    "output_tokens": ev["usage"].get("output_tokens"),
                    "total_cost_usd": None,
                }
        if messages:
            parsed["summary"] = messages[-1].strip()
        if usage_total:
            parsed["usage"] = usage_total
        return parsed

    return parsed


def classify_failure(
    *,
    raw_text: str = "",
    exit_code: int | None = None,
    timed_out: bool = False,
    cancelled: bool = False,
    orphaned: bool = False,
) -> str | None:
    if timed_out:
        return "timeout"
    if cancelled:
        return None
    if orphaned:
        return "process_crash"
    if exit_code == 0:
        return None
    low = raw_text.lower()
    if any(
        tok in low
        for tok in (
            "not logged in",
            "unauthorized",
            "invalid api key",
            "authentication",
            "auth login",
            "subscription access",
            "use an anthropic api key",
            "401",
        )
    ):
        return "authentication_failure"
    if any(tok in low for tok in ("permission denied", "approval required", "blocked by policy", "sandbox denied", "operation not permitted")):
        return "permission_denied"
    if any(tok in low for tok in ("unrecognized option", "unknown option", "invalid argument", "not found", "command not found")):
        return "startup_failure"
    if exit_code is not None and exit_code != 0:
        return "process_crash"
    return "startup_failure"
