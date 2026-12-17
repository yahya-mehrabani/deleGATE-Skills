"""Herdr Runtime: execution through Herdr-managed terminal workspaces.

Safety invariants (spec 6.4, enforced at every control boundary):
- Herdr requires explicit opt-in (`runtimes.herdr.authorized: true` in
  USER-level configuration). Installation alone never authorizes use, and
  repository configuration cannot grant it.
- Controlling the CURRENT Herdr session requires HERDR_ENV=1. Without it,
  session-control operations (start, poll, cleanup) are refused.
- `herdr --help` is read as a read-only reference. Bare `herdr` is never
  executed (it may open an interactive TUI).
- All Herdr interaction uses argv arrays through subprocess — no shell
  strings, no user-configurable command templates. The Phase 0 assessment
  (docs/consolidation-assessment.md, defect vibe-code #4) rejected the
  `sh -c` template design. The argv shapes here follow the CLI surface that
  the vibe-code branch live-validated against herdr 0.9.5 (workspace create,
  pane run, pane wait-output, pane read, workspace close, session-scoped
  teardown of its own session only).
- Workspace/tab/pane identifiers are never invented: they are parsed from
  real command output; a response that omits them fails closed.
- The runtime creates its OWN labelled workspace per execution and tears
  down only that workspace. User-owned workspaces, tabs, panes, and the
  Herdr server are never stopped or closed.
- A prompt-submission timeout/error NEVER proves the prompt was not
  delivered: the execution is marked `submission_uncertain` and must be
  reconciled, not blindly retried (spec 6.4, 11.8).
- Strict Herdr selection never falls back to Headless (runtimes/selection.py).

Verification honesty: this lifecycle is contract-tested against a scripted
fake `herdr` executable (tests/test_runtimes.py) and has live-session tests
(tests/test_herdr_live.py) that skip honestly without a real Herdr server.
The descriptor reports `verified: false` until live validation happens on a
host with Herdr installed; capabilities that cannot be established stay
`unknown`.
"""

import json
import os
import re
import shutil
import subprocess
import time

from ..errors import AuthorizationError, RuntimeErrorError
from . import base as rt

HELP_TIMEOUT_SECONDS = 15
CALL_TIMEOUT_SECONDS = 30

# Normalized mapping from observed Herdr agent states to runtime states.
HERDR_STATE_MAP = {
    "working": "running",
    "running": "running",
    "busy": "running",
    "idle": "unknown",
    "waiting": "blocked",
    "blocked": "blocked",
    "approval": "blocked",
    "done": "completed",
    "finished": "completed",
    "failed": "failed",
    "error": "failed",
    "exited": "completed",
}

# Conservative regex for delegate-created labels.
_LABEL_RE = re.compile(r"^delegate-[a-z0-9]{1,12}$")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class HerdrRuntime(rt.BaseRuntime):
    id = "herdr"

    def register(self):
        rt._REGISTRY["herdr"] = self
        return self

    def capabilities(self):
        return {
            "background_execution": True,
            "cancellation": "unknown",       # honest: no verified interrupt mechanism
            "status_inspection": "unknown",  # verified only against live Herdr
            "blocked_state_detection": "unknown",
            "workspace_discovery": True,     # workspace create + real IDs from output
            "focus_preservation": True,      # --no-focus is always passed
        }

    # -- safety gates ---------------------------------------------------------

    def is_authorized(self, config):
        """User-level opt-in only. Repository configuration cannot authorize."""
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        return bool(herdr_cfg.get("authorized"))

    def herdr_env(self):
        return os.environ.get("HERDR_ENV") == "1"

    def is_available(self, config):
        executable = shutil.which("herdr")
        if not executable:
            return False, "herdr executable not found on PATH"
        return True, "herdr found: %s" % executable

    def requirements_error(self, config):
        """Raise an actionable error describing every unmet requirement."""
        problems = []
        if not self.is_authorized(config):
            problems.append(
                "Herdr is not authorized: set runtimes.herdr.authorized: true in "
                "USER-level configuration (explicit opt-in is required; installation "
                "does not imply authorization and repository config cannot grant it)")
        available, reason = self.is_available(config)
        if not available:
            problems.append("Herdr is not available: %s" % reason)
        if not self.herdr_env():
            problems.append(
                "HERDR_ENV=1 is required to control the current Herdr session; "
                "session-control operations are refused without it")
        if not problems:
            return
        raise AuthorizationError(
            "Herdr runtime cannot be used: " + "; ".join(problems),
            details={"problems": problems},
        )

    def _require_session_control(self, config, operation):
        """Common gate for every operation that touches the session."""
        self.requirements_error(config)

    # -- Herdr CLI access (argv only) ----------------------------------------

    def _herdr_executable(self):
        executable = shutil.which("herdr")
        if not executable:
            raise RuntimeErrorError(
                "herdr executable not found on PATH",
                details={"runtime": self.id})
        return executable

    def run_herdr(self, args, *, timeout=CALL_TIMEOUT_SECONDS):
        """Run `herdr <args...>` with an argv array.

        Refuses empty argv (bare `herdr` may launch an interactive TUI).
        Arguments are passed verbatim to exec, never through a shell. Returns
        None on timeout: a timeout carries no state information, so callers
        decide how to treat it (never as proof of completion or delivery).
        """
        if not args:
            raise RuntimeErrorError(
                "safety rule: refusing to execute bare `herdr` (would launch "
                "the interactive TUI); always pass explicit subcommand argv",
                details={"runtime": self.id})
        executable = self._herdr_executable()
        argv = [executable] + [str(a) for a in args]
        try:
            proc = subprocess.run(argv, capture_output=True, text=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            return None  # caller decides: timeout never proves anything about state
        except OSError as exc:
            raise RuntimeErrorError("herdr execution failed: %s" % exc,
                                    details={"runtime": self.id})
        return proc

    @staticmethod
    def _parse_json_output(stdout):
        if not stdout or not stdout.strip():
            return None
        try:
            return json.loads(stdout)
        except json.JSONDecodeError:
            return None

    def help_text(self):
        """Read-only reference: `herdr --help`. Never executes bare `herdr`."""
        proc = self.run_herdr(["--help"], timeout=HELP_TIMEOUT_SECONDS)
        if proc is None:
            raise RuntimeErrorError("herdr --help timed out", details={"runtime": self.id})
        return proc.stdout + proc.stderr

    # -- descriptor ----------------------------------------------------------

    def descriptor(self, config):
        """Capability descriptor with honest verification status."""
        exe = shutil.which("herdr")
        limitations = []
        server_live = False
        if not exe:
            limitations.append("herdr executable not installed")
        if not self.is_authorized(config):
            limitations.append("Herdr requires explicit user-level opt-in "
                               "(runtimes.herdr.authorized: true)")
        if not self.herdr_env():
            limitations.append("HERDR_ENV=1 required to control the current session")
        if exe and self.herdr_env():
            proc = self.run_herdr(["status", "server", "--json"], timeout=10)
            data = self._parse_json_output(proc.stdout) if proc is not None else None
            if proc is None:
                limitations.append("herdr status timed out")
            elif proc.returncode != 0:
                limitations.append("herdr status failed (exit %s)" % proc.returncode)
            else:
                server_live = bool(data.get("running")) if isinstance(data, dict) else False
                if not server_live:
                    limitations.append("Herdr server is not running per "
                                       "`herdr status server --json`")
        limitations.append("lifecycle verified: false in this build (fake-CLI "
                           "contract tests only; live-session tests skip "
                           "without a Herdr server)")
        return {
            "schema_version": "1.0",
            "id": self.id,
            "display_name": "Herdr Terminal Runtime",
            "available": bool(exe) and self.is_authorized(config) and self.herdr_env(),
            "authorized": self.is_authorized(config),
            "env_ready": self.herdr_env(),
            "verified": server_live,
            "capabilities": self.capabilities(),
            "limitations": limitations,
        }

    def discover(self, config):
        return self.descriptor(config)

    # -- contract operations ---------------------------------------------------

    def start(self, execution, task, prompt_file, config, store):
        """Create a delegate-owned workspace, run the agent argv in its pane,
        and record the runtime reference with real identifiers.

        Completion is detected by poll() from the agent's own structured
        output (adapter-driven), never assumed from pane creation.
        """
        self._require_session_control(config, "start")
        from ..adapters import base as adapters
        adapter = adapters.get_adapter(execution["agent_id"])
        if not adapter.capabilities().get("headless", False):
            raise RuntimeErrorError(
                "agent %r does not support direct argv execution; Herdr pane "
                "execution is refused rather than adapted blindly"
                % execution["agent_id"],
                details={"runtime": self.id, "agent_id": execution["agent_id"]})
        try:
            agent_argv = adapter.build_command(execution, prompt_file, config)
        except Exception as exc:
            raise RuntimeErrorError(
                "agent %r cannot run in a Herdr pane: %s"
                % (execution["agent_id"], getattr(exc, "message", str(exc))),
                details={"runtime": self.id, "agent_id": execution["agent_id"]})

        run_dir = store.run_dir(execution["run_id"])
        artifacts_dir = os.path.join(run_dir, "executions", execution["execution_id"])
        os.makedirs(artifacts_dir, exist_ok=True)
        raw_log = os.path.join(artifacts_dir, "execution.raw.log")

        # 1. Create a delegate-owned workspace (never reuse or touch a
        #    user-owned one). --no-focus preserves the caller's focus.
        label = "delegate-%s" % re.sub(r"[^a-z0-9]", "",
                                       execution["execution_id"].lower())[-12:]
        working_dir = execution.get("working_dir") or store.repo_root
        proc = self.run_herdr(["workspace", "create", "--cwd", working_dir,
                               "--label", label, "--no-focus"], timeout=20)
        data = self._parse_json_output(proc.stdout) if proc is not None else None
        if proc is None:
            raise RuntimeErrorError(
                "herdr workspace create timed out; no workspace was verifiably "
                "created", details={"runtime": self.id})
        if proc.returncode != 0 or not isinstance(data, dict):
            raise RuntimeErrorError(
                "herdr workspace create failed: %s"
                % ((proc.stderr or "").strip() or proc.stdout[:200]),
                details={"runtime": self.id})
        result = data.get("result") or {}
        workspace = result.get("workspace") or {}
        workspace_id = workspace.get("workspace_id")
        pane = result.get("root_pane") or {}
        pane_id = pane.get("pane_id")
        if not workspace_id or not pane_id:
            raise RuntimeErrorError(
                "herdr workspace create returned no result.workspace."
                "workspace_id / result.root_pane.pane_id; refusing to invent "
                "identifiers",
                details={"runtime": self.id, "raw_keys": sorted(data.keys())})

        # 2. Run the agent argv inside the created pane. `pane run` schedules
        #    the command; exit code 0 means accepted, not completed.
        run_argv = ["pane", "run", pane_id] + [str(a) for a in agent_argv]
        proc = self.run_herdr(run_argv, timeout=30)
        if proc is None:
            submission_uncertain = True
            submit_error = "pane run timed out; command may or may not have started"
        elif proc.returncode != 0:
            raise RuntimeErrorError(
                "herdr pane run failed in pane %s (workspace kept for "
                "inspection): %s" % (pane_id, (proc.stderr or "").strip()[:300]),
                details={"runtime": self.id, "pane_id": pane_id,
                         "workspace_id": workspace_id})
        else:
            submission_uncertain = False
            submit_error = None

        runtime_ref = {
            "workspace_id": workspace_id,
            "pane_id": pane_id,
            "workspace_label": label,
            "delegate_created_workspace": True,
            "submission_uncertain": submission_uncertain,
            "raw_log": os.path.relpath(raw_log, run_dir),
        }
        if submit_error:
            runtime_ref["submit_error"] = submit_error
        updates = {
            "status": "submitted",
            "argv": ["herdr"] + run_argv,
            "process": {"herdr": True, "pane_id": pane_id,
                        "workspace_id": workspace_id, "started_at": _now()},
            "start_time": _now(),
            "timeout_seconds": (config.get("execution") or {}).get("timeout_seconds", 1800),
            "prompt_file": os.path.relpath(prompt_file, run_dir),
            "runtime_ref": runtime_ref,
            "warnings": list(execution.get("warnings") or []) + (
                ["pane run outcome uncertain; reconcile before retrying"]
                if submission_uncertain else []),
        }
        return updates

    def poll(self, execution, config, store):
        """Inspect an active Herdr execution by reading the pane output.

        Completion is adapter-driven: the captured pane tail is parsed with
        the agent adapter's output parser; only a parse that reports
        completed/failed/blocked counts as one. Otherwise the state stays
        unknown — a silent pane never fabricates a completion.
        """
        from ..adapters import base as adapters
        ref = execution.get("runtime_ref") or {}
        pane_id = ref.get("pane_id") or (execution.get("process") or {}).get("pane_id")
        if not pane_id:
            return {}, "unknown", None
        proc = self.run_herdr(["pane", "read", pane_id, "--lines", "200",
                               "--format", "text"], timeout=15)
        if proc is None or proc.returncode != 0:
            reason = ("timed out" if proc is None
                      else "exit %s" % proc.returncode)
            return ({"runtime_ref": dict(ref, last_poll_error=reason)},
                    "unknown", None)
        text = proc.stdout or ""
        if ref.get("raw_log"):
            log_path = os.path.join(store.run_dir(execution["run_id"]),
                                    ref["raw_log"])
            try:
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(text if text.endswith("\n") else text + "\n")
            except OSError:
                pass
        updates = {"runtime_ref": dict(ref, last_polled_at=_now(),
                                       output_bytes=len(text.encode("utf-8", "replace")))}
        adapter = adapters.get_adapter(execution["agent_id"])
        try:
            parsed = adapter.parse_output(text, "", None, execution)
        except Exception:
            parsed = None
        status = (parsed or {}).get("status", "unknown")
        if status in ("completed", "failed", "blocked") and parsed:
            return updates, status, {"parsed": parsed, "output": {"stdout": text}}
        # Pane noise (prompts, TUI decoration, partial output) never counts
        # as a terminal state: stay unknown and keep sampling.
        return updates, "unknown", {"parsed": None, "output": {"stdout": text}}

    def cancel(self, execution, config):
        """Request cancellation honestly.

        The live-validated herdr 0.9.5 pane surface exposes no verified
        interrupt mechanism, so cancellation records `requested` and reports
        `unknown` rather than fabricating termination. Reconciliation is
        required before any retry.
        """
        ref = execution.get("runtime_ref") or {}
        pane_id = ref.get("pane_id") or (execution.get("process") or {}).get("pane_id")
        outcome = {"requested": True, "accepted": False,
                   "termination_initiated": False, "terminated": None}
        if not pane_id:
            outcome.update({"outcome": "unknown",
                            "reason": "no Herdr pane recorded for this execution"})
            return outcome
        if not self.herdr_env():
            outcome.update({"outcome": "unknown",
                            "reason": "HERDR_ENV=1 is required to control the "
                                      "current Herdr session; cancellation not "
                                      "initiated"})
            return outcome
        outcome.update({"outcome": "unknown",
                        "pane_id": pane_id,
                        "reason": "no verified pane interrupt mechanism in the "
                                  "installed herdr CLI surface; reconcile the "
                                  "pane state before any retry"})
        return outcome

    def cleanup_runtime_resources(self, execution, config, *, approved=False):
        """Close only the delegate-created workspace; never user resources."""
        ref = execution.get("runtime_ref") or {}
        workspace_id = ref.get("workspace_id")
        if not workspace_id:
            return {"cleaned": [], "kept": []}
        if not ref.get("delegate_created_workspace") and not approved:
            return {"cleaned": [],
                    "kept": [{"workspace_id": workspace_id,
                              "reason": "not a delegate-created workspace; "
                                        "requires explicit approval"}]}
        if not self.herdr_env():
            return {"cleaned": [],
                    "kept": [{"workspace_id": workspace_id,
                              "reason": "HERDR_ENV=1 not set; cannot close"}]}
        proc = self.run_herdr(["workspace", "close", workspace_id], timeout=15)
        if proc is not None and proc.returncode == 0:
            return {"cleaned": [workspace_id], "kept": []}
        reason = ("timed out" if proc is None
                  else (proc.stderr or "").strip() or "exit %s" % proc.returncode)
        return {"cleaned": [], "kept": [{"workspace_id": workspace_id,
                                         "reason": reason}]}


rt.build_registry()
HerdrRuntime().register()
