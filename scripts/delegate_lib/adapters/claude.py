import json

from .base import Adapter, last_json_object, parsed

READ_TOOLS = "Read,Glob,Grep"


class ClaudeAdapter(Adapter):
    id = "claude"
    display_name = "Claude Code"
    executable = "claude"
    herdr_kind = "claude"
    read_only_enforcement = "tool_restriction"
    effort_map = {"low": "low", "medium": "medium", "high": "high", "extra_high": "xhigh", "max": "max"}
    limitations = ["workspace_write uses acceptEdits: shell commands that need approval are denied in headless runs",
                   "read_only limits built-in tools to Read/Glob/Grep and ignores configured MCP servers"]

    def auth_status(self, env=None):
        proc = self.probe(["auth", "status"], env)
        data = last_json_object(proc.stdout) if proc else None
        return bool(data["loggedIn"]) if data and "loggedIn" in data else None

    def _permission(self, permission):
        if permission == "read_only":
            return ["--permission-mode", "dontAsk", "--tools", READ_TOOLS, "--strict-mcp-config",
                    "--allowedTools", READ_TOOLS]
        if permission == "full":
            return ["--dangerously-skip-permissions"]
        return ["--permission-mode", "acceptEdits"]

    def _selection(self, request):
        args = []
        if request.get("model"):
            args += ["--model", request["model"]]
        if request.get("effort"):
            args += ["--effort", self.effort_map[request["effort"]]]
        return args

    def command(self, request):
        argv = [self.resolve(), "-p", "--output-format", "json", "--json-schema", json.dumps(request["schema"])]
        argv += self._selection(request) + self._permission(request["permission"]) + self.extra_args()
        return argv, request["prompt"], {}

    def parse(self, stdout, stderr, exit_code, request):
        data = last_json_object(stdout)
        if not data:
            return parsed(final_text=stdout, error=(stderr or "no JSON result").strip()[-2000:])
        models = sorted((data.get("modelUsage") or {}).keys())
        warnings = []
        if data.get("permission_denials"):
            warnings.append(f"{len(data['permission_denials'])} tool call(s) were denied by permissions")
        return parsed(
            final_text=data.get("result") or "", structured=data.get("structured_output"),
            effective_model=", ".join(models) or None, usage=data.get("usage"), cost_usd=data.get("total_cost_usd"),
            session_id=data.get("session_id"), warnings=warnings,
            error=(data.get("result") or data.get("subtype") or "error") if data.get("is_error") else None)

    def herdr_args(self, request):
        return self._selection(request) + self._permission(request["permission"]) + self.extra_args(), {}
