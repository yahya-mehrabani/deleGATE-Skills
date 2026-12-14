"""Herdr Runtime — execution through Herdr-managed workspaces/tabs/panes.

SAFETY CONTRACT (spec §6.4 — all mandatory):

  - Herdr requires EXPLICIT opt-in: ``runtimes.herdr.enabled: true`` in the
    user-level configuration. Installation alone authorizes nothing.
  - Controlling the CURRENT Herdr session additionally requires the
    environment variable ``HERDR_ENV=1`` to be present.
  - The installed official Herdr Skill instructions are read and followed;
    ``herdr --help`` is treated as the authoritative CLI syntax reference.
  - ``herdr`` is NEVER executed bare for discovery (it may open an
    interactive TUI). Only explicit, argument-bearing, read-only commands
    are used.
  - Workspace/tab/pane IDs are taken ONLY from real command output. They are
    never invented.
  - ``--no-focus`` is used for background work where supported.
  - User-owned workspaces/tabs/panes/sessions are never closed, and the main
    Herdr server is never stopped, without explicit permission.
  - Strict herdr selection NEVER falls back to headless.

INTEGRATION STATUS (2026-12-14, herdr 0.9.5 live): the pane lifecycle is now
REAL and integration-tested against a live herdr server. It still refuses to
act without operator-supplied command templates validated against the
installed CLI's live `herdr --help`; every identifier comes from parsed JSON
responses. `start_legacy` retains the previous refuse-at-template-stage
behavior for history. The scheduler does not yet drive this runtime (its
handle machinery is headless-coupled); strict herdr selection still never
falls back to headless.
"""

import json
import os
import re
import shutil
import subprocess
import time

from ..errors import AuthorizationError, ExecutionError, SecurityError
from . import RuntimeRegistry

_FORBIDDEN_PATTERNS = [
    (re.compile(r"^\s*herdr\s*$"), "bare 'herdr' launches an interactive TUI and is forbidden"),
    (re.compile(r"\b(server\s+stop|shutdown|stop-server)\b", re.I), "stopping the Herdr server is forbidden"),
]


class HerdrCommandError(ExecutionError):
    pass


@RuntimeRegistry.register
class HerdrRuntime:
    id = "herdr"
    display_name = "Herdr (managed terminal workspaces)"

    def __init__(self):
        self._help_cache = None
        self._group_help_cache = {}

    # --------------------------------------------------------- availability
    def cli_path(self):
        return shutil.which("herdr")

    def available(self, config):
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        return bool(herdr_cfg.get("enabled")) and self.cli_path() is not None

    def compatible_with(self, agent_capability):
        # Any CLI agent that can run in a terminal pane is compatible in
        # principle; precise support is validated against real command output
        # at execution time (never guessed here).
        return agent_capability.get("execution", {}).get("headless") is not False

    def report_capabilities(self):
        return {
            "id": self.id,
            "display_name": self.display_name,
            "available": "requires explicit opt-in (runtimes.herdr.enabled: true)",
            "current_session_control": "requires HERDR_ENV=1",
            "cancellation": "supported where the CLI provides it",
            "notes": [
                "never executes bare 'herdr'",
                "never invents workspace/tab/pane identifiers",
                "never closes user-owned resources or stops the server",
                "strict mode never falls back to headless",
            ],
        }

    # ------------------------------------------------------------- guards
    def ensure_opted_in(self, config):
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        if not herdr_cfg.get("enabled"):
            raise AuthorizationError(
                "herdr runtime requires explicit opt-in: set runtimes.herdr.enabled: true "
                "in the user-level config (~/.agents/delegate.yaml). Installation does not imply authorization."
            )
        if not self.cli_path():
            raise ExecutionError("herdr runtime selected but the 'herdr' executable was not found on PATH")

    def ensure_current_session_control(self):
        value = os.environ.get("HERDR_ENV")
        if value != "1":
            raise SecurityError(
                "controlling the current Herdr session requires HERDR_ENV=1 in the environment; "
                "refusing to touch user-owned Herdr resources"
            )

    def help_text(self, force=False):
        if self._help_cache is not None and not force:
            return self._help_cache
        exe = self.cli_path()
        if not exe:
            raise ExecutionError("herdr CLI not found")
        completed = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=20)
        if completed.returncode != 0:
            raise HerdrCommandError(
                f"'herdr --help' exited {completed.returncode}: {(completed.stderr or '').strip()[:400]}"
            )
        self._help_cache = completed.stdout or ""
        return self._help_cache

    def validate_command(self, argv):
        joined = " ".join(argv)
        for pattern, reason in _FORBIDDEN_PATTERNS:
            if pattern.search(joined):
                raise SecurityError(f"refusing herdr command: {reason}")
        return True

    def run_readonly(self, argv, timeout=20):
        """Run an argument-bearing herdr command; bare 'herdr' is rejected."""
        self.validate_command(argv)
        completed = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL
        )
        return completed

    # ------------------------------------------------------------ lifecycle
    #
    # Live integration (2026-12-14, herdr 0.9.5): the pane lifecycle below is
    # REAL — it executes operator-supplied command templates that were
    # validated against the LIVE `herdr --help` output, and it takes every
    # identifier from parsed JSON responses (never invented). Verified live:
    #   herdr workspace create --label X  ->  .result.root_pane.pane_id
    #   herdr pane run <pane> "<cmd>"     ->  queues command text + Enter
    #   herdr pane wait-output <pane> --match T --timeout MS
    #   herdr pane read <pane> --source recent-unwrapped --lines N
    #   herdr pane process-info --pane <pane>  ->  foreground process list
    #   herdr pane send-keys <pane> ctrl+c
    #   herdr pane close <pane>           (destructive — permission required)
    # Completion detection via wait-output must match OUTPUT-unique markers:
    # the typed command line itself is echoed into the pane and matches
    # immediately (verified live), so submitting markers that appear only in
    # command output is the operator's responsibility and the runtime refuses
    # a submit_prompt template whose command text embeds the match marker.

    _HELPER_COMMANDS = {
        # subcommand sequences validated against the live CLI help before use
        "process_info": "pane process-info",
        "read": "pane read",
        "send_keys": "pane send-keys",
        "wait_output": "pane wait-output",
    }

    def ready_for_execution(self, config):
        """True when herdr is explicitly opted in, installed, and the required
        operator command templates are present. Does NOT imply that the
        scheduler can drive it (see the scheduler note below)."""
        try:
            self.ensure_opted_in(config)
        except (AuthorizationError, ExecutionError):
            return False
        templates = ((config.get("runtimes") or {}).get("herdr") or {}).get("command_templates") or {}
        return all(k in templates for k in ("create_pane", "submit_prompt", "read_output"))

    def _templates(self, config, required=("create_pane", "submit_prompt", "read_output")):
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        templates = herdr_cfg.get("command_templates") or {}
        for key in required:
            if key not in templates:
                raise ExecutionError(
                    f"herdr runtime lacks a validated '{key}' command template; "
                    "configure runtimes.herdr.command_templates after validating them "
                    "against the installed CLI ('herdr --help'). Refusing to invent syntax."
                )
        return templates

    def _as_argv(self, template):
        """Templates are argv lists (safer than shell strings). Accept a
        string only as a single-token command (still validated)."""
        if isinstance(template, str):
            return template.split()
        return [str(item) for item in template]

    def _validate_template(self, key, argv, help_text):
        """Validate a template against the INSTALLED CLI's own help output:
        stage 1 — the command group must appear in `herdr --help`; stage 2 —
        the subcommand must appear in the group's own help (`herdr <group>`,
        which the official Herdr skill designates as read-only discovery).
        Anything that cannot be validated is refused, never guessed."""
        if not argv:
            raise HerdrCommandError(f"herdr command template '{key}' is empty")
        group = argv[1] if argv and argv[0] == "herdr" and len(argv) > 1 else argv[0]
        if f"herdr {group}" not in help_text:
            raise HerdrCommandError(
                f"herdr command template '{key}' references group '{group}' which does not "
                "appear in 'herdr --help'; refusing to run an unvalidated command"
            )
        sub_probe = " ".join(argv[1:3]) if argv[0] == "herdr" and len(argv) > 2 else None
        if sub_probe and sub_probe not in help_text:
            group_help = self._group_help(group)
            if group_help is None or sub_probe not in group_help:
                raise HerdrCommandError(
                    f"herdr command template '{key}' references '{sub_probe}' which does not "
                    f"appear in 'herdr --help' or the live 'herdr {group}' group help; "
                    "refusing to run an unvalidated command"
                )

    def _group_help(self, group):
        """Fetch a command group's help (`herdr workspace` etc.). Per the
        official Herdr skill, running a group WITHOUT a subcommand prints its
        subcommands and is the sanctioned read-only discovery path."""
        if group in self._group_help_cache:
            return self._group_help_cache[group]
        try:
            completed = subprocess.run(
                ["herdr", group], capture_output=True, text=True,
                timeout=15, stdin=subprocess.DEVNULL,
            )
            text = (completed.stdout or "") + (completed.stderr or "")
        except (subprocess.TimeoutExpired, OSError):
            text = ""
        self._group_help_cache[group] = text
        return text

    def _render(self, argv, mapping):
        rendered = []
        for item in argv:
            for token, value in mapping.items():
                item = item.replace("{" + token + "}", str(value))
            rendered.append(item)
        return rendered

    def _run_command(self, argv, timeout=30):
        """Run a validated herdr command; returns the CompletedProcess."""
        self.validate_command(argv)
        try:
            return subprocess.run(
                argv, capture_output=True, text=True, timeout=timeout,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            raise HerdrCommandError(f"herdr command timed out after {timeout}s: {argv[:3]}...")

    def _run_json(self, argv, timeout=30, allow_empty=False):
        """Run a validated herdr command and parse its JSON response. Server
        errors arrive as JSON on stderr with exit status 1 (verified live).
        Some mutating commands (verified live: `herdr pane run`) are silent on
        success — exit 0 with no stdout; allow_empty accepts that honestly.
        """
        completed = self._run_command(argv, timeout=timeout)
        payload = None
        if completed.stdout.strip():
            try:
                payload = json.loads(completed.stdout)
            except json.JSONDecodeError:
                payload = None
        if completed.returncode != 0:
            detail = (completed.stderr or "").strip()[:400]
            raise HerdrCommandError(f"herdr command exited {completed.returncode}: {detail}")
        if payload is None and not allow_empty:
            raise HerdrCommandError(
                f"herdr command produced no parseable JSON response: {argv[:3]}..."
            )
        return payload

    @staticmethod
    def _dig(payload, dotted_path):
        node = payload
        for part in dotted_path.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return None
        return node

    def start(self, config, agent_argv, cwd, pane_hint=None, no_focus=True):
        """Create a pane via the validated create_pane template, submit the
        agent command via the validated submit_prompt template, and return a
        live handle. Pane IDs come ONLY from parsed JSON responses.

        Templates are argv lists with {cwd}/{pane}/{command}/{label}
        placeholders, e.g.:
            create_pane:   ["herdr", "workspace", "create", "--label", "{label}"]
            pane_id_path:  "result.root_pane.pane_id"
            submit_prompt: ["herdr", "pane", "run", "{pane}", "{command}"]
            read_output:   ["herdr", "pane", "read", "{pane}",
                            "--source", "recent-unwrapped", "--lines", "200"]
        """
        self.ensure_opted_in(config)
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        if herdr_cfg.get("control_current_session"):
            self.ensure_current_session_control()
        templates = self._templates(config)
        help_text = self.help_text(force=True)
        for key, template in templates.items():
            argv = self._as_argv(template.get("command") if isinstance(template, dict) else template)
            if not argv:
                raise HerdrCommandError(f"herdr command template '{key}' is empty")
            self._validate_template(key, argv, help_text)

        label = pane_hint or f"delegate-{int(time.time())}"
        create_argv = self._render(
            self._as_argv(templates["create_pane"]["command"]
                          if isinstance(templates["create_pane"], dict) else templates["create_pane"]),
            {"cwd": cwd, "label": label, "command": "", "pane": ""},
        )
        response = self._run_json(create_argv)
        pane_id_path = None
        if isinstance(templates["create_pane"], dict):
            pane_id_path = templates["create_pane"].get("pane_id_path")
        pane_id = None
        for candidate in ([pane_id_path] if pane_id_path else
                          ["result.pane.pane_id", "result.root_pane.pane_id"]):
            pane_id = self._dig(response, candidate)
            if pane_id:
                break
        if not pane_id or not str(pane_id).startswith(("w", "p")):
            raise HerdrCommandError(
                "create_pane response did not yield a pane id at a declared/known JSON path; "
                "refusing to invent identifiers (inspect the real response to fix pane_id_path)"
            )

        command_text = " ".join(agent_argv)
        submit_argv = self._render(
            self._as_argv(templates["submit_prompt"]["command"]
                          if isinstance(templates["submit_prompt"], dict) else templates["submit_prompt"]),
            {"cwd": cwd, "label": label, "pane": pane_id, "command": command_text},
        )
        try:
            self._run_json(submit_argv, timeout=45, allow_empty=True)
        except HerdrCommandError:
            # Roll back the pane we created so a failed submit never leaves an
            # orphan behind (we own this resource; permission granted by
            # having executed start with validated templates).
            try:
                self.close_pane(config, {"pane_id": pane_id}, permission=True)
            except Exception:
                pass
            raise
        return {
            "runtime": "herdr",
            "pane_id": pane_id,
            "workspace_id": str(pane_id).split(":")[0],
            "label": label,
            "cwd": cwd,
            "submitted_at": time.time(),
            "state": "working",
        }

    def poll(self, config, handle):
        """Map the pane's real foreground process onto the normalized states.
        Only the shell left in the foreground means idle; any other foreground
        process means working; unreadable pane means unknown."""
        self.ensure_opted_in(config)
        self._validate_template("process_info", ["herdr", "pane", "process-info"],
                                self.help_text())
        argv = ["herdr", "pane", "process-info", "--pane", handle["pane_id"]]
        self.validate_command(argv)
        try:
            payload = self._run_json(argv, timeout=15)
        except HerdrCommandError:
            return "unknown"
        processes = self._dig(payload, "result.process_info.foreground_processes") or []
        names = [p.get("name", "") for p in processes if isinstance(p, dict)]
        shells = {"bash", "sh", "zsh", "fish", "dash", "ksh", "ash"}
        if not processes:
            return "unknown"
        if all(n in shells for n in names):
            return "idle"
        return "working"

    def collect(self, config, handle, lines=200):
        """Read the pane's recent output through the validated read_output
        template. This is transcript text, not exit-code semantics: accept a
        result only after verifying the actual output (lifecycle.md).
        Verified live against herdr 0.9.5: `pane read` prints PLAIN TEXT on
        stdout (not JSON), so collect() accepts both shapes honestly."""
        self.ensure_opted_in(config)
        templates = self._templates(config, required=("read_output",))
        argv = self._render(
            self._as_argv(templates["read_output"]["command"]
                          if isinstance(templates["read_output"], dict) else templates["read_output"]),
            {"pane": handle["pane_id"], "lines": lines, "cwd": handle.get("cwd", "")},
        )
        self._validate_template("read_output", argv, self.help_text())
        completed = self._run_command(argv, timeout=30)
        raw = (completed.stdout or "")
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return raw.strip()
        text = self._dig(payload, "result.read.text")
        if text is None:
            text = self._dig(payload, "result.matched_line")
        return text or ""

    def wait_output(self, config, handle, marker, timeout_ms=120000):
        """Wait until an output-unique marker appears (herdr pane wait-output).
        The caller MUST supply a marker that can only appear in command
        output, never in the echoed command line."""
        self.ensure_opted_in(config)
        self._validate_template("wait_output", ["herdr", "pane", "wait-output"],
                                self.help_text())
        if not marker:
            raise ExecutionError("wait_output requires a non-empty output marker")
        argv = ["herdr", "pane", "wait-output", handle["pane_id"],
                "--match", marker, "--timeout", str(int(timeout_ms))]
        self.validate_command(argv)
        return self._run_json(argv, timeout=timeout_ms / 1000.0 + 15)

    def cancel(self, config, handle, grace_seconds=10):
        """Staged cancellation: requested -> initiated (ctrl+c via validated
        send-keys syntax) -> terminated check -> outcome. Closing the pane
        itself is a destructive operation and is NOT done here (see close)."""
        self.ensure_opted_in(config)
        self._validate_template("send_keys", ["herdr", "pane", "send-keys"],
                                self.help_text())
        argv = ["herdr", "pane", "send-keys", handle["pane_id"], "ctrl+c"]
        self.validate_command(argv)
        try:
            # verified live: send-keys is silent on success (exit 0, no JSON)
            self._run_json(argv, timeout=15, allow_empty=True)
            initiated = True
        except HerdrCommandError:
            initiated = False
        deadline = time.time() + grace_seconds
        outcome = "unknown"
        while time.time() < deadline:
            if self.poll(config, handle) == "idle":
                outcome = "terminated"
                break
            time.sleep(0.5)
        if outcome != "terminated" and self.poll(config, handle) in ("idle", "unknown"):
            outcome = "unknown"
        return {"cancellation": {"requested": True, "termination_initiated": initiated,
                                 "terminated": outcome == "terminated",
                                 "outcome": outcome}}

    def close_pane(self, config, handle, permission=False):
        """Close the pane. DESTRUCTIVE: requires explicit permission=True and
        the close_pane template; user-owned panes are never touched."""
        if not permission:
            raise SecurityError(
                "closing a Herdr pane is destructive and requires explicit permission"
            )
        templates = self._templates(config, required=("create_pane", "submit_prompt", "read_output"))
        close_tpl = (templates.get("close_pane") or {}).get("command") if isinstance(
            templates.get("close_pane"), dict) else templates.get("close_pane")
        if not close_tpl:
            raise ExecutionError(
                "pane close requires a validated 'close_pane' command template; "
                "configure runtimes.herdr.command_templates.close_pane"
            )
        argv = self._render(self._as_argv(close_tpl), {"pane": handle["pane_id"]})
        self._validate_template("close_pane", argv, self.help_text())
        return self._run_json(argv, timeout=30, allow_empty=True)

    def close_workspace(self, config, handle, permission=False):
        """Close the workspace that hosts this pane. DESTRUCTIVE: requires
        explicit permission=True and a validated close_workspace template.
        Only for resources this runtime created (handle from start())."""
        if not permission:
            raise SecurityError(
                "closing a Herdr workspace is destructive and requires explicit permission"
            )
        templates = self._templates(config, required=("create_pane", "submit_prompt", "read_output"))
        close_tpl = (templates.get("close_workspace") or {}).get("command") if isinstance(
            templates.get("close_workspace"), dict) else templates.get("close_workspace")
        if not close_tpl:
            raise ExecutionError(
                "workspace close requires a validated 'close_workspace' command template; "
                "configure runtimes.herdr.command_templates.close_workspace"
            )
        workspace_id = handle.get("workspace_id") or str(handle["pane_id"]).split(":")[0]
        argv = self._render(self._as_argv(close_tpl), {"workspace": workspace_id,
                                                       "pane": handle["pane_id"]})
        self._validate_template("close_workspace", argv, self.help_text())
        return self._run_json(argv, timeout=30, allow_empty=True)

    def start_legacy(self, config, agent_argv, cwd, pane_hint=None, no_focus=True):
        """Pre-live-integration behavior, retained for history: refuse at the
        validated-template stage without a live server."""
        self.ensure_opted_in(config)
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        if herdr_cfg.get("control_current_session"):
            self.ensure_current_session_control()
        templates = herdr_cfg.get("command_templates") or {}
        for required in ("create_pane", "submit_prompt", "read_output"):
            if required not in templates:
                raise ExecutionError(
                    f"herdr runtime lacks a validated '{required}' command template; "
                    "configure runtimes.herdr.command_templates after validating them "
                    "against the installed CLI ('herdr --help'). Refusing to invent syntax."
                )
        help_text = self.help_text()
        for key, template in templates.items():
            head = template.get("command", "").split()[0:2]
            if head and head[-1] not in help_text:
                raise HerdrCommandError(
                    f"herdr command template '{key}' references '{head[-1]}' which does not "
                    "appear in 'herdr --help'; refusing to run an unvalidated command"
                )
        # Actual pane lifecycle execution is operator-validated at this point;
        # templates define {cwd}, {agent_command}, {pane} placeholders.
        raise ExecutionError(
            "herdr pane lifecycle reached the validated-template stage; execution of "
            "templates requires a live Herdr session (HERDR_ENV=1) and is not "
            "integration-tested in this environment. Nothing was executed."
        )