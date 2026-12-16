"""Help-driven adapters for compatible CLI coding agents.

No provider flags are assumed: invocation capabilities are inferred from the
installed binary's own help output. Unknown options remain unknown and are not
emitted. Providers not exposing a recognizable non-interactive prompt interface
are discovered but cannot be launched headlessly.
"""
from __future__ import annotations
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from .base import AgentAdapter, Invocation, ParsedOutput
from ..errors import AdapterError, ConfigurationError
from ..models import Capability
from ..security import redact_text
from ..util import sha256_file

HELP_TIMEOUT = 8

class HelpDrivenCLIAdapter(AgentAdapter):
    canonical_id = "unknown"
    display_name = "Unknown CLI agent"
    executable_names: tuple[str, ...] = ()
    prompt_style = "unknown"

    def __init__(self, config: dict[str, Any] | None = None):
        self.config = config or {}
        self.executable: str | None = None
        self.cli_version: str | None = None
        self.help_text = ""
        self.exec_help = ""
        self.probe_warnings: list[str] = []
        self.flags: set[str] = set()
        self.prompt_mode = "unknown"
        self.subcommand: str | None = None
        self.output_mode = "text"
        self.effort_values: list[str] | None = None
        self.discovered_capabilities: dict[str, str] = {}
        self.permission_profile = "unknown"

    def _run_probe(self, argv: list[str]) -> str:
        try:
            completed = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=HELP_TIMEOUT, check=False, env={"PATH": __import__("os").environ.get("PATH", ""), "HOME": __import__("os").environ.get("HOME", ""), "LANG": "C", "LC_ALL": "C"})
            return (completed.stdout or "") + "\n" + (completed.stderr or "")
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.probe_warnings.append(f"Probe failed for {argv[0]}: {type(exc).__name__}")
            return ""

    @staticmethod
    def _parse_flags(help_text: str) -> set[str]:
        flags = set(re.findall(r"(?<![\w-])(--[a-zA-Z0-9][a-zA-Z0-9-]*)(?![\w-])", help_text))
        flags.update(re.findall(r"(?<![\w-])(-[A-Za-z])(?![\w-])", help_text))
        return flags

    def _probe(self) -> None:
        self.executable = next((shutil.which(candidate) for candidate in self.executable_names if shutil.which(candidate)), None)
        if not self.executable:
            return
        self.cli_version = self._run_probe([self.executable, "--version"]).strip().splitlines()[0:1]
        self.cli_version = self.cli_version[0][:200] if self.cli_version else None
        self.help_text = self._run_probe([self.executable, "--help"])
        self.flags = self._parse_flags(self.help_text)
        self._inspect_execution_help()
        self._derive_capabilities()

    def _inspect_execution_help(self) -> None:
        # Only probe a provider subcommand after the root help documents it.
        lowered = self.help_text.lower()
        if self.canonical_id == "codex" and re.search(r"\bexec\b", lowered):
            self.subcommand = "exec"
            self.exec_help = self._run_probe([self.executable, "exec", "--help"])
        elif self.canonical_id == "opencode" and re.search(r"\brun\b", lowered):
            self.subcommand = "run"
            self.exec_help = self._run_probe([self.executable, "run", "--help"])
        elif self.canonical_id == "antigravity" and re.search(r"\b(run|exec)\b", lowered):
            candidate = "run" if re.search(r"\brun\b", lowered) else "exec"
            self.subcommand = candidate
            self.exec_help = self._run_probe([self.executable, candidate, "--help"])
        else:
            self.exec_help = self.help_text
        if self.exec_help:
            self.flags |= self._parse_flags(self.exec_help)

    def _derive_capabilities(self) -> None:
        help_text = (self.exec_help or self.help_text).lower()
        # Prompt interfaces are recognized only from concrete options/usage text.
        if self.canonical_id == "claude" and ({"--print", "-p"} & self.flags):
            self.prompt_mode = "claude-print-stdin" if re.search(r"stdin|standard input", help_text) else "claude-print-arg"
        elif self.canonical_id == "codex" and self.subcommand == "exec" and re.search(r"\[?prompt\]?|<prompt>|\[message\]", help_text):
            self.prompt_mode = "codex-exec-stdin" if re.search(r"stdin|standard input|pass `-`", help_text) else "codex-exec-arg"
        elif self.canonical_id == "opencode" and self.subcommand == "run" and re.search(r"message|prompt", help_text):
            self.prompt_mode = "opencode-run-arg"
        elif self.canonical_id == "gemini" and ({"--prompt", "-p"} & self.flags):
            self.prompt_mode = "gemini-prompt-stdin" if re.search(r"stdin|standard input", help_text) else "gemini-prompt-arg"
        elif self.canonical_id == "antigravity" and ({"--prompt", "-p"} & self.flags):
            self.prompt_mode = "antigravity-prompt-arg"
        if "--json" in self.flags:
            self.output_mode = "json"
        elif "--output-format" in self.flags and re.search(r"\bjson\b", help_text):
            self.output_mode = "output-format"
        else:
            self.output_mode = "text"
        effort_flag = "--reasoning-effort" if "--reasoning-effort" in self.flags else ("--effort" if "--effort" in self.flags else None)
        self.effort_values = None
        if effort_flag:
            # Keep accepted values unknown unless the help text explicitly enumerates them.
            values = set(re.findall(r"\b(low|medium|high|xhigh|extra_high|extra-high)\b", help_text))
            if values:
                self.effort_values = sorted(values)
        self.discovered_capabilities = {
            "headless": "supported" if self.prompt_mode != "unknown" else "unknown",
            "structured_output": "supported" if self.output_mode != "text" else ("unknown" if "--output-format" in self.flags else "unsupported"),
            "model_selection": "supported" if "--model" in self.flags else "unknown",
            "effort_selection": "supported" if effort_flag else "unknown",
            "cancellation": "supported",  # local process signal, not provider/session cancellation
            "permission_configuration": "supported" if any(x in self.flags for x in ("--sandbox", "--permission-mode", "--approval-policy")) else "unknown",
            "session_continuation": "unknown",
            "authentication_check": "unknown",
        }
        configured_permission = self.config.get("_trusted_permission_mode")
        permission_flag = next((flag for flag in ("--sandbox", "--permission-mode", "--approval-policy") if flag in self.flags), None)
        safe_modes = {"workspace-write", "read-only", "default", "plan", "acceptedits", "ask"}
        if configured_permission and configured_permission.lower() in safe_modes and permission_flag and configured_permission.lower() in help_text:
            self.permission_profile = f"configured:{configured_permission}"
        elif permission_flag:
            self.permission_profile = "configurable_but_unset"


    def discover(self) -> Capability:
        self._probe()
        installed = self.executable is not None
        authorized = True
        if self.config.get("allow") is not None:
            authorized = self.canonical_id in self.config.get("allow", [])
        limitations = list(self.probe_warnings)
        if not installed:
            limitations.append("Executable not found on PATH")
        elif self.prompt_mode == "unknown":
            limitations.append("Installed CLI help did not establish a safe non-interactive prompt interface; execution disabled")
        if self.discovered_capabilities.get("authentication_check") == "unknown":
            limitations.append("Authentication state cannot be determined without a provider-specific non-interactive check")
        from ..util import hashlib_sha
        help_digest = hashlib_sha((self.help_text + self.exec_help).encode("utf-8")) if installed else None
        return Capability(
            id=self.canonical_id, display_name=self.display_name,
            executable=self.executable or self.executable_names[0],
            adapter_version=self.adapter_version, cli_version=self.cli_version,
            discovered=installed, installed=installed, authenticated=None,
            supported=self.prompt_mode != "unknown", authorized=authorized,
            runtimes={"headless": "supported" if self.prompt_mode != "unknown" else "unknown", "herdr": "unknown"},
            execution=self.discovered_capabilities or {"headless": "unknown"},
            models={"selection": self.discovered_capabilities.get("model_selection", "unknown"), "available": "unknown"},
            efforts={"selection": self.discovered_capabilities.get("effort_selection", "unknown"), "values": self.effort_values},
            permission_profile=self.permission_profile, limitations=limitations, help_digest=help_digest,
        )

    def _build_prompt_args(self, prompt: str) -> tuple[list[str], str]:
        if self.prompt_mode == "claude-print-stdin":
            return ["--print" if "--print" in self.flags else "-p"], "stdin"
        if self.prompt_mode == "claude-print-arg":
            return (["--print", prompt] if "--print" in self.flags else ["-p", prompt]), "arg"
        if self.prompt_mode == "codex-exec-stdin":
            return ["exec", "-"], "stdin"
        if self.prompt_mode == "codex-exec-arg":
            return ["exec", prompt], "arg"
        if self.prompt_mode == "opencode-run-arg":
            return ["run", prompt], "arg"
        if self.prompt_mode == "gemini-prompt-stdin":
            return (["--prompt"] if "--prompt" in self.flags else ["-p"]), "stdin"
        if self.prompt_mode == "gemini-prompt-arg":
            return (["--prompt", prompt] if "--prompt" in self.flags else ["-p", prompt]), "arg"
        if self.prompt_mode == "antigravity-prompt-arg":
            return (["--prompt", prompt] if "--prompt" in self.flags else ["-p", prompt]), "arg"
        raise AdapterError(f"{self.canonical_id} does not expose a recognized non-interactive prompt interface")

    def build_invocation(self, prompt: str, task: dict[str, Any], config: dict[str, Any], cwd: Path) -> Invocation:
        if not self.executable:
            raise AdapterError(f"{self.canonical_id} executable is unavailable")
        if self.prompt_mode == "unknown":
            raise AdapterError(f"{self.canonical_id} non-interactive invocation is not validated by its installed CLI help")
        args, prompt_channel = self._build_prompt_args(prompt)
        prompt_arg = None
        if prompt_channel == "arg" and args:
            prompt_arg = args.pop()
        raw_cfg = config.get("agents", {}).get("config", {}).get(self.canonical_id, {})
        requested_model = task.get("requested_model") or raw_cfg.get("model")
        requested_effort = task.get("requested_effort") or raw_cfg.get("effort")
        if task.get("modifies_repository"):
            permission_mode = self.config.get("_trusted_permission_mode")
            safe_modes = {"workspace-write", "read-only", "default", "plan", "acceptEdits", "ask"}
            permission_flag = next((flag for flag in ("--sandbox", "--permission-mode", "--approval-policy") if flag in self.flags), None)
            if permission_mode and permission_mode.lower() in {mode.lower() for mode in safe_modes} and permission_flag and permission_mode.lower() in (self.exec_help or self.help_text).lower():
                args.extend([permission_flag, permission_mode])
            elif not config.get("security", {}).get("allow_unverified_agent_permissions", False):
                raise ConfigurationError(
                    f"{self.canonical_id} permission profile is unknown or unset for a repository-modifying task; "
                    "configure an explicitly supported safe permission_mode in trusted user settings or obtain an approved user-level policy exception"
                )
        if requested_model:
            if "--model" not in self.flags:
                raise ConfigurationError(f"{self.canonical_id} does not advertise --model; cannot honor requested model")
            args.extend(["--model", requested_model])
        if requested_effort:
            effort_flag = "--reasoning-effort" if "--reasoning-effort" in self.flags else ("--effort" if "--effort" in self.flags else None)
            if not effort_flag:
                raise ConfigurationError(f"{self.canonical_id} does not advertise a reasoning-effort option")
            mapping = raw_cfg.get("effort_mapping", {})
            mapped = mapping.get(requested_effort, requested_effort)
            if self.effort_values is None:
                raise ConfigurationError(f"{self.canonical_id} help does not enumerate supported effort values; refusing unvalidated effort {requested_effort!r}")
            if mapped not in self.effort_values:
                raise ConfigurationError(f"Effort {requested_effort!r} maps to {mapped!r}, not among CLI-advertised values {self.effort_values}")
            args.extend([effort_flag, mapped])
        output_format = "text"
        if self.output_mode == "json":
            args.append("--json")
            output_format = "json"
        elif self.output_mode == "output-format":
            args.extend(["--output-format", "json"])
            output_format = "json"
        if prompt_arg is not None:
            args.append(prompt_arg)
        if prompt_channel == "stdin":
            stdin_prompt = prompt
        else:
            stdin_prompt = ""
        argv = [self.executable, *args]
        timeout = int(task.get("timeout_seconds") or config.get("execution", {}).get("timeout_seconds", 1800))
        return Invocation(argv=argv, prompt=stdin_prompt, cwd=cwd, environment={}, timeout_seconds=timeout,
                          output_format=output_format, requested_model=requested_model, requested_effort=requested_effort,
                          effective_model=None, effective_effort=None,
                          selection_reason="validated from installed CLI help; effective values remain unknown unless provider reports them")

    def parse_output(self, stdout: str, stderr: str, exit_code: int, config: dict[str, Any]) -> ParsedOutput:
        clean_out = redact_text(stdout, config)
        clean_err = redact_text(stderr, config)
        structured = None
        if self.output_mode == "json" or (self.output_mode == "output-format" and clean_out.lstrip().startswith("{")):
            try:
                obj = json.loads(clean_out)
                if isinstance(obj, dict):
                    structured = obj
            except json.JSONDecodeError:
                # Preserve raw output; never silently accept invalid structured output.
                return ParsedOutput("invalid", "CLI advertised structured output but returned invalid JSON", clean_out, clean_err,
                                    error={"classification": "result_validation_failure", "message": "Invalid JSON response"})
        if exit_code == 0:
            status, error = "completed", None
        else:
            lowered = clean_err.lower()
            if any(word in lowered for word in ("unauthorized", "not authenticated", "authentication", "api key")):
                classification = "authentication_failure"
                status = "blocked"
            elif any(word in lowered for word in ("permission denied", "operation not permitted", "approval required")):
                classification = "permission_denied"
                status = "blocked"
            else:
                classification = "process_crash"
                status = "failed"
            error = {"classification": classification, "exit_code": exit_code, "message": clean_err[-2000:] or f"CLI exited with code {exit_code}"}
        summary = ""
        if structured:
            for key in ("result", "summary", "message", "content", "response"):
                value = structured.get(key)
                if isinstance(value, str) and value:
                    summary = value
                    break
        if not summary:
            summary = clean_out.strip() or clean_err.strip() or ("Agent process completed without textual output" if exit_code == 0 else f"Agent process exited with code {exit_code}")
        return ParsedOutput(status, summary[:12000], clean_out, clean_err, structured=structured, error=error,
                            warnings=["Provider-reported effective model/effort are not inferred from requested arguments"])

class ClaudeAdapter(HelpDrivenCLIAdapter):
    canonical_id, display_name, executable_names = "claude", "Claude Code", ("claude",)
class CodexAdapter(HelpDrivenCLIAdapter):
    canonical_id, display_name, executable_names = "codex", "OpenAI Codex", ("codex",)
class OpenCodeAdapter(HelpDrivenCLIAdapter):
    canonical_id, display_name, executable_names = "opencode", "OpenCode", ("opencode",)
class GeminiAdapter(HelpDrivenCLIAdapter):
    canonical_id, display_name, executable_names = "gemini", "Gemini CLI", ("gemini",)
class AntigravityAdapter(HelpDrivenCLIAdapter):
    canonical_id, display_name, executable_names = "antigravity", "Google Antigravity", ("agy", "antigravity")
