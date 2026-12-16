import json
import re

from .base import Adapter, json_lines, parsed


class OpenCodeAdapter(Adapter):
    id = "opencode"
    display_name = "OpenCode"
    executable = "opencode"
    herdr_kind = "opencode"
    herdr_effort = False
    model_needs_provider = True
    structured_output = False
    read_only_enforcement = "policy"
    effort_map = {"minimal": "minimal", "low": "low", "medium": "medium", "high": "high", "extra_high": "xhigh",
                  "max": "max"}
    limitations = ["effort maps to --variant, which is provider specific and may be unsupported by a model",
                   "read_only is a permission policy, not a sandbox; configured MCP tools are not covered by it",
                   "no effort selection in interactive (Herdr) sessions"]

    def auth_status(self, env=None):
        proc = self.probe(["auth", "list"], env, timeout=60)
        if proc and proc.returncode == 0:
            match = re.search(r"(\d+)\s+credential", proc.stdout + proc.stderr)
            if match and int(match.group(1)) > 0:
                return True
        return None  # providers can also come from env vars, config or free tiers

    def _env(self, request):
        env = {"OPENCODE_DISABLE_AUTOUPDATE": "1"}
        if request["permission"] == "read_only":
            env["OPENCODE_PERMISSION"] = json.dumps(
                {"edit": "deny", "bash": "deny", "task": "deny", "external_directory": "deny"})
        elif request["permission"] == "workspace_write":
            env["OPENCODE_PERMISSION"] = json.dumps({"edit": "allow", "external_directory": "deny"})
        if not request.get("repo_trusted"):
            env["OPENCODE_DISABLE_PROJECT_CONFIG"] = "1"
        return env

    def command(self, request):
        argv = [self.resolve(), "run", "--format", "json", "--dir", request["cwd"]]
        if request.get("model"):
            argv += ["-m", request["model"]]
        if request.get("effort"):
            argv += ["--variant", self.effort_map[request["effort"]]]
        if request["permission"] == "full":
            argv += ["--auto"]
        return argv + self.extra_args(), request["prompt"], self._env(request)

    def parse(self, stdout, stderr, exit_code, request):
        result = parsed()
        texts, cost, tokens = [], None, {}
        for event in json_lines(stdout):
            kind, part = event.get("type"), event.get("part") or {}
            result["session_id"] = event.get("sessionID") or result["session_id"]
            if kind == "text":
                texts.append(part.get("text", ""))
            elif kind == "step_finish":
                if isinstance(part.get("cost"), (int, float)):
                    cost = (cost or 0) + part["cost"]
                for key, value in (part.get("tokens") or {}).items():
                    if isinstance(value, (int, float)):
                        tokens[key] = tokens.get(key, 0) + value
            elif kind == "error":
                error = event.get("error") or {}
                result["error"] = (error.get("data") or {}).get("message") or error.get("name") or "error"
        result.update(final_text="\n".join(texts), cost_usd=cost, usage=tokens or None)
        if exit_code != 0 and not result["error"]:
            result["error"] = (stderr or "opencode run failed").strip()[-2000:]
        return result

    def herdr_args(self, request):
        args = ["-m", request["model"]] if request.get("model") else []
        if request["permission"] == "full":
            args.append("--auto")
        return args + self.extra_args(), self._env(request)
