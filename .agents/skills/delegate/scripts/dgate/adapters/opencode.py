"""OpenCode adapter — verified against opencode CLI 1.19.6 (real integration).

Verified behavior of `opencode run` (1.19.6):
  - the prompt is read from stdin (positional message args also exist, but
    stdin keeps credentials out of argv and matches our prompt-file flow);
  - `--format json` emits JSONL events: `text` parts carry the response,
    `step_finish` (reason "stop") marks normal completion;
  - errors are reported as in-band `{"type": "error", ...}` events with
    exit code 0 — the exit code alone never proves success;
  - `-m provider/model` selects a model; `opencode models` lists available
    model identifiers;
  - `--variant` exposes provider-specific reasoning effort but failed
    server-side in testing, so canonical efforts stay unsupported here.
"""

import json
import subprocess

from .base import BaseAdapter, register


class OpenCodeAdapter(BaseAdapter):
    id = "opencode"
    display_name = "OpenCode"
    adapter_version = "1.2"
    executable_names = ["opencode"]
    documented_cli = "opencode run --format json (verified against 1.19.6)"

    def capabilities(self):
        return {
            "headless": True,
            "structured_output": True,
            "model_selection": True,
            "effort_selection": False,
            "cancellation": "unknown",
            "authentication_check": "unknown",
            "permission_flags": True,
            "session_continuation": True,
            "stdin_prompt": True,
        }

    def effort_mapping(self):
        return {}

    def known_models(self):
        try:
            proc = subprocess.run(["opencode", "models"], capture_output=True,
                                  text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if proc.returncode != 0:
            return []
        return [line.strip() for line in proc.stdout.splitlines()
                if line.strip() and "/" in line][:200]

    def limitations(self):
        return [
            "In-band errors arrive as JSON events with exit code 0; the exit "
            "code alone is not trusted (handled by the parser).",
            "Reasoning effort: `--variant` exists but is provider-specific "
            "and failed server-side in testing; canonical efforts are "
            "rejected rather than silently mapped.",
            "Some listed free models return server-side UnknownError; model "
            "availability is not guaranteed by this adapter.",
            "Non-interactive file writes require the CLI's `--auto` permission "
            "flag, which auto-approves permission prompts; delegate only adds "
            "it on explicit opt-in (agents.config.opencode.auto_approve).",
        ]

    def build_command(self, execution, prompt_file, config):
        argv = ["opencode", "run", "--format", "json"]
        if execution.get("requested_model"):
            argv += ["-m", execution["requested_model"]]
        if self._auto_approve(execution, config):
            argv += ["--auto"]
        return argv

    def _auto_approve(self, execution, config):
        """`--auto` auto-approves opencode permission prompts (file writes).

        It is only added when explicitly opted in via agent configuration
        (`agents.config.opencode.auto_approve: true`) — never by default,
        because it weakens the CLI's permission control.
        """
        if execution.get("auto_approve") is not None:
            return bool(execution["auto_approve"])
        acfg = ((config.get("agents") or {}).get("config") or {}).get(self.id) or {}
        return bool(acfg.get("auto_approve"))

    def prompt_stdin(self, prompt_file):
        with open(prompt_file, "r", encoding="utf-8") as fh:
            return fh.read()

    def parse_output(self, stdout, stderr, exit_code, execution):
        result = {
            "status": "unknown", "summary": None, "findings": [],
            "errors": [], "effective_model": execution.get("requested_model"),
            "effective_effort": None,
        }
        texts = []
        saw_error = False
        finish_reason = None
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            etype = event.get("type")
            if etype == "text":
                text = (event.get("part") or {}).get("text")
                if text:
                    texts.append(text)
            elif etype == "step_finish":
                finish_reason = (event.get("part") or {}).get("reason")
            elif etype == "error":
                saw_error = True
                detail = event.get("error") or {}
                data = detail.get("data") or {}
                result["errors"].append(
                    "%s: %s" % (detail.get("name", "UnknownError"),
                                str(data.get("message", ""))[:500]))
        if texts:
            result["summary"] = "\n".join(texts).strip()[-4000:]
        if saw_error:
            result["status"] = "failed"
        elif texts and finish_reason == "stop":
            result["status"] = "completed"
        elif exit_code is not None and exit_code != 0:
            result["status"] = "failed"
            result["errors"].append(
                stderr.strip() or "opencode exited with code %s" % exit_code)
        return result

    def classify_error(self, exit_code, stderr):
        if exit_code == 0:
            return "unknown"
        text = (stderr or "").lower()
        if "auth" in text or "login" in text or "credential" in text:
            return "authentication_failure"
        if "not found" in text or "enoent" in text:
            return "startup_failure"
        if "permission" in text:
            return "permission_denied"
        return "process_crash"


register(OpenCodeAdapter)
