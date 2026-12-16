import json

from .base import Adapter, last_json_object, parsed


class AgyAdapter(Adapter):
    id = "agy"
    display_name = "Antigravity CLI"
    executable = "agy"
    herdr_kind = "agy"
    read_only_enforcement = "unverified"
    effort_map = {"low": "low", "medium": "medium", "high": "high", "extra_high": "xhigh", "max": "max"}
    limitations = ["built from the published CLI documentation; not run against an installed agy",
                   "no documented non-interactive authentication check",
                   "read_only uses plan mode, unverified as a write barrier, so such tasks get a disposable worktree",
                   "headless runs soft-deny actions that need approval and still exit 0"]

    def _common(self, request):
        args = []
        if request.get("model"):
            args += ["--model", request["model"]]
        if request.get("effort"):
            args += ["--effort", self.effort_map[request["effort"]]]
        if request["permission"] == "full":
            args.append("--dangerously-skip-permissions")
        else:
            args += ["--mode", "plan" if request["permission"] == "read_only" else "accept-edits", "--sandbox"]
        return args + self.extra_args()

    def command(self, request):
        argv = [self.resolve(), "-p", request["prompt"], "--output-format", "json",
                "--json-schema", json.dumps(request["schema"])]
        return argv + self._common(request), None, {}

    def parse(self, stdout, stderr, exit_code, request):
        warnings = []
        if any(word in (stderr or "").lower() for word in ("denied", "permissions.allow")):
            warnings.append("agy reported a denied action; see the stderr log")
        data = last_json_object(stdout)
        if not data:
            return parsed(final_text=stdout, warnings=warnings, error=(stderr or "no JSON result").strip()[-2000:])
        status = data.get("status")
        error = None
        if status != "SUCCESS":
            error = data.get("error") or f"agy status {status}"
        return parsed(final_text=data.get("response") or "", structured=data.get("structured_output"),
                      usage=data.get("usage"), session_id=data.get("conversation_id"), warnings=warnings, error=error)

    def herdr_args(self, request):
        return self._common(request), {}
