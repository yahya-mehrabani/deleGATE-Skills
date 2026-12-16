import json
from pathlib import Path

from .base import Adapter, json_lines, parsed


class CodexAdapter(Adapter):
    id = "codex"
    display_name = "Codex CLI"
    executable = "codex"
    herdr_kind = "codex"
    read_only_enforcement = "sandbox"
    effort_map = {"minimal": "minimal", "low": "low", "medium": "medium", "high": "high", "extra_high": "xhigh"}
    limitations = ["effort is passed with -c model_reasoning_effort, which Codex marks as a deprecated override",
                   "supported effort levels vary by model; the effective model and effort are not reported",
                   "'max' effort is not mapped (not verified)"]

    def auth_status(self, env=None):
        proc = self.probe(["login", "status"], env)
        if not proc:
            return None
        if proc.returncode == 0:
            return True
        return False if "not logged in" in (proc.stdout + proc.stderr).lower() else None

    def _selection(self, request):
        args = []
        if request.get("model"):
            args += ["-m", request["model"]]
        if request.get("effort"):
            args += ["-c", f'model_reasoning_effort="{self.effort_map[request["effort"]]}"']
        return args

    def _sandbox(self, permission):
        if permission == "full":
            return ["--dangerously-bypass-approvals-and-sandbox"]
        return ["-s", "read-only" if permission == "read_only" else "workspace-write"]

    def command(self, request):
        argv = [self.resolve(), "exec", "--json", "--skip-git-repo-check", "-C", request["cwd"],
                "--output-schema", request["schema_path"], "-o", request["output_path"]]
        argv += self._sandbox(request["permission"]) + self._selection(request) + self.extra_args()
        return argv + ["-"], request["prompt"], {}

    def parse(self, stdout, stderr, exit_code, request):
        result = parsed()
        for event in json_lines(stdout):
            kind = event.get("type")
            if kind == "thread.started":
                result["session_id"] = event.get("thread_id")
            elif kind == "item.completed" and (event.get("item") or {}).get("type") == "agent_message":
                result["final_text"] = event["item"].get("text", "")
            elif kind == "turn.completed":
                result["usage"] = event.get("usage")
                result["error"] = None
            elif kind == "turn.failed":
                result["error"] = (event.get("error") or {}).get("message", "turn failed")
            elif kind == "error":
                result["error"] = event.get("message", "error")
        output = Path(request.get("output_path") or "")
        if output.is_file() and output.stat().st_size:
            result["final_text"] = output.read_text(encoding="utf-8", errors="replace")
        try:
            value = json.loads(result["final_text"])
            result["structured"] = value if isinstance(value, dict) else None
        except json.JSONDecodeError:
            pass
        if exit_code != 0 and not result["error"]:
            result["error"] = (stderr or "codex exec failed").strip()[-2000:]
        return result

    def herdr_args(self, request):
        args = self._selection(request) + self._sandbox(request["permission"])
        if request["permission"] != "full":
            args += ["-a", "on-request"]
        return args + self.extra_args(), {}
