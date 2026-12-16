"""Interactive agents in Herdr panes, following Herdr's official agent skill.

Completion is proven by a result file, never by an idle pane. Prompts are never
resubmitted when delivery is uncertain, and dialogs are never answered for the user.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from ..util import redact, secret_values
from ..worktree import EXCHANGE
from .base import Runtime, StartupError


def call(args: list, timeout: float = 90):
    """(ok, data, error_code). Errors are JSON on stderr with exit 1; usage errors exit 2."""
    try:
        proc = subprocess.run([shutil.which("herdr") or "herdr", *args], capture_output=True, text=True,
                              timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return False, "herdr is not installed", "not_installed"
    except subprocess.TimeoutExpired:
        return False, "herdr command timed out", "timeout"
    raw = proc.stdout if proc.returncode == 0 else proc.stderr
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = raw
    if proc.returncode == 0:
        return True, data, None
    code = data.get("error", {}).get("code") if isinstance(data, dict) else None
    return False, data, code or ("usage_error" if proc.returncode == 2 else "herdr_error")


def _dig(data, *keys):
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data


class HerdrRuntime(Runtime):
    id = "herdr"
    poll_seconds = 1.0

    def available(self):
        if not shutil.which("herdr"):
            return False, "herdr is not installed"
        if os.environ.get("HERDR_ENV") != "1":
            return False, "not running inside a Herdr pane (HERDR_ENV is not 1)"
        return True, ""

    def capabilities(self):
        return {"background": True, "cancel": "keystrokes, best effort", "environment_allowlist": False,
                "live_status": "idle/working/blocked/done/unknown"}

    def initialize(self, ctx):
        ok, reason = self.available()
        if not ok:
            raise StartupError(reason, "runtime_unavailable")
        exchange = Path(ctx.cwd) / EXCHANGE / ctx.execution_id
        exchange.mkdir(parents=True, exist_ok=True)
        (Path(ctx.cwd) / EXCHANGE / ".gitignore").write_text("*\n", encoding="utf-8")
        agent_args, pane_env = ctx.adapter.herdr_args(ctx.request)
        pane_env = dict(pane_env, **ctx.markers)
        env_args = [x for k, v in pane_env.items() for x in ("--env", f"{k}={v}")]

        if ctx.herdr["layout"] == "tab":
            command = ["tab", "create", "--cwd", str(ctx.cwd), "--label", f"delegate {ctx.task_id}", "--no-focus"]
            if os.environ.get("HERDR_WORKSPACE_ID"):
                command += ["--workspace", os.environ["HERDR_WORKSPACE_ID"]]
            ok, data, code = call(command + env_args)
            pane = _dig(data, "result", "root_pane", "pane_id")
        else:
            anchor = ["--pane", ctx.sibling_pane] if ctx.sibling_pane else ["--current"]
            direction = "down" if ctx.sibling_pane else "right"
            command = ["pane", "split", *anchor, "--direction", direction, "--cwd", str(ctx.cwd), "--no-focus"]
            ok, data, code = call(command + env_args)
            pane = _dig(data, "result", "pane", "pane_id")
        if not ok or not pane:
            raise StartupError(f"Herdr could not create a pane ({code}): {data}")

        name = "dg-" + ctx.execution_id.rsplit("-", 1)[-1]
        handle = {"pane": pane, "name": name, "exchange": exchange, "submitted": False, "worked": False,
                  "settled_since": None, "blocked": False}
        ctx.record(herdr={"pane_id": pane, "agent_name": name, "created_by_delegate": True})
        timeout_ms = ctx.herdr["start_timeout_ms"]
        ok, data, code = call(["agent", "start", name, "--kind", ctx.adapter.herdr_kind, "--pane", pane,
                               "--timeout", str(timeout_ms), "--", *agent_args], timeout_ms / 1000 + 30)
        if not ok and code == "agent_not_ready":
            handle["blocked"] = True  # a startup dialog; the user has to answer it
        elif not ok:
            call(["pane", "close", pane])  # ours, and no input was ever sent
            raise StartupError(f"Herdr could not start the agent ({code}): {data}")
        ctx.event("process_started", pane_id=pane, agent_name=name)
        return handle

    def _prompt(self, ctx, handle):
        relative = f"{EXCHANGE}/{ctx.execution_id}"
        prompt = ctx.request["prompt"] + (f"\n# Result file\nAlso write the same JSON object, without the marker "
                                          f"lines, to {relative}/result.json. This is the one file you may write "
                                          f"even on a read-only task.\n")
        (handle["exchange"] / "prompt.md").write_text(prompt, encoding="utf-8")
        ok, data, code = call(["agent", "prompt", handle["name"],
                               f"Read {relative}/prompt.md and follow it exactly."])
        if not ok and code == "agent_blocked":
            handle["blocked"] = True  # nothing was sent
            return
        handle["submitted"] = True
        handle["submitted_at"] = time.monotonic()
        ctx.state("submitted")
        ctx.event("input_submitted", certain=ok, error_code=code)

    def submit(self, ctx, handle):
        if handle["blocked"]:
            ctx.state("blocked", errors=[self._blocked_message(handle)])
        else:
            self._prompt(ctx, handle)

    @staticmethod
    def _blocked_message(handle):
        return (f"Agent {handle['name']} in pane {handle['pane']} is waiting on an approval or question. "
                "Answer it in Herdr; Delegate does not answer dialogs.")

    def _result(self, handle):
        try:
            value = json.loads((handle["exchange"] / "result.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    def status(self, ctx, handle):
        ok, data, code = call(["agent", "get", handle["name"]])
        if not ok:
            if self._result(handle):
                return "done"
            handle["failures"] = handle.get("failures", 0) + 1
            return "lost" if handle["failures"] >= 5 else "working"
        handle["failures"] = 0
        state = _dig(data, "result", "agent", "agent_status") or "unknown"
        if state == "blocked":
            handle["settled_since"] = None
            ctx.state("blocked", errors=[self._blocked_message(handle)])
            return "blocked"
        if state == "working":
            handle["worked"] = True
            handle["settled_since"] = None
            if handle["submitted"]:
                ctx.state("running")
            return "working"
        if state in ("idle", "done"):
            if not handle["submitted"]:
                handle["blocked"] = False
                self._prompt(ctx, handle)
                return "working"
            handle["settled_since"] = handle["settled_since"] or time.monotonic()
            settled = time.monotonic() - handle["settled_since"]
            if self._result(handle) and settled >= min(2.0, ctx.herdr["settle_seconds"]):
                return "done"
            if settled >= ctx.herdr["settle_seconds"]:
                return "done" if handle["worked"] else "lost"
        return "working"  # 'unknown' proves nothing either way

    def cancel(self, ctx, handle):
        ctx.state(cancellation="terminating")
        call(["agent", "send-keys", handle["name"], "esc"])
        call(["agent", "send-keys", handle["name"], "ctrl+c"])
        time.sleep(min(ctx.grace, 3))
        ok, data, _ = call(["agent", "get", handle["name"]])
        state = _dig(data, "result", "agent", "agent_status") if ok else None
        return "accepted" if state in ("idle", "done") else "unknown"

    def collect(self, ctx, handle):
        ok, data, _ = call(["agent", "read", handle["name"], "--source", "recent-unwrapped", "--lines", "500"])
        transcript = (_dig(data, "result", "read", "text") if isinstance(data, dict) else data) if ok else ""
        transcript = str(transcript or "")[-ctx.limits["output_bytes"] :]
        (ctx.log_dir / "transcript.log").write_text(redact(transcript, secret_values()), encoding="utf-8")
        result = self._result(handle)
        end = "finished"
        if not result and "DELEGATE_RESULT_END" not in transcript.split("Read " + EXCHANGE)[-1]:
            end = "lost"  # settled without evidence of completion
        return {"end": end, "exit_code": None, "stdout": transcript, "stderr": "", "structured": result,
                "warnings": [] if result else ["No result file was written by the agent"]}
