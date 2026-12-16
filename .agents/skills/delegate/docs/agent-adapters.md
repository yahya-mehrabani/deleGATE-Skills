# Agent adapter development

Implement an adapter in `scripts/delegate_lib/adapters/` and register it in `adapters/registry.py`.

## Contract

Subclass `AgentAdapter` from `adapters/base.py` and implement:

- `discover() -> Capability`: canonical ID, display name, executable, adapter version, CLI version, authentication state (`true`, `false`, or `None` when unknown), supported runtime/capability values, permission profile, limitations, and help digest.
- `build_invocation(prompt, task, config, cwd) -> Invocation`: a validated argv array, explicit stdin prompt or prompt argument, allowlisted environment, timeout, and requested/effective model/effort fields.
- `parse_output(stdout, stderr, exit_code, config) -> ParsedOutput`: normalized status, summary, optional structured object, error classification, and warnings.

Use `supported`, `unsupported`, or `unknown` for capability values. Do not infer authentication, available models, reasoning effort, cancellation, or session support from the provider name.

## CLI adapter rules

The included CLI adapter probes only installed executable `--version` and `--help`, and provider subcommand help only when the root help documents that subcommand. It derives prompt style from advertised syntax and emits flags only when discovered. It avoids shell strings and keeps command construction inside the adapter.

Before adding provider support:

1. Inspect the installed executable help and provider documentation.
2. Add fixtures for supported and unsupported CLI versions.
3. Verify prompt channel, structured output, model and effort flags, accepted effort values, permission mode, cancellation semantics, and exit-code interpretation.
4. Preserve unknown capabilities rather than guessing.
5. Add a mocked adapter test and, where available, a real CLI integration test.

## Authorization

The adapter's `discover()` describes the executable; `registry.discover_agents()` computes authorization separately from trusted user allowlists, explicitly trusted repository allowlists, and per-Run approvals. Provider installation or adapter support never grants authorization.

## Current providers

- `claude`: Claude Code CLI (`claude`).
- `codex`: OpenAI Codex CLI (`codex`, `exec` subcommand only when advertised).
- `opencode`: OpenCode CLI (`opencode`, `run` subcommand only when advertised).
- `gemini`: Gemini CLI (`gemini`).
- `antigravity`: Antigravity CLI (`agy` or `antigravity`).

These are adapter candidates, not an assertion that any CLI is installed or supported in a given environment. The local adapter probes are version-aware at runtime. Authentication checks are `unknown` unless a safe non-interactive check is available.
